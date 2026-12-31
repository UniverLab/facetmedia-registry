"""The comfy package runner: stills, edits and clips with ComfyUI.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull). ``run`` links facet's models into the pinned ComfyUI
checkout, fills the selected flow's graph and downloads the PNGs (or the MP4
of a clip) it produced; an edit flow uploads the piece's reference image
first and a clip uploads each entry's first frame, filling ``$image`` with
the name the server answered; ``verify`` opens every PNG with Pillow (and
every clip with FFmpeg) and checks its pixel size (and its resolution, frame
rate and frame count); ``preview`` writes the preview file of the asset's
kind; ``doctor`` checks the GPU, the models, their license tiers and the
checkout at ``quick`` and probes the server at ``full``.

ComfyUI itself is a ``[engine.server]``: facet clones the pinned revision,
builds its venv and starts ``main.py`` for the duration of the verb, passing
the free port and the base URL through ``{{port}}`` and ``FACET_SERVER_URL``.

The package-agnostic ComfyUI client (server calls, flows, video probe and
doctor checks) lives in the registry's shared module ``comfyclient``,
pulled into the environment as ``facet_lib.comfyclient``; this runner keeps
only comfy's flows, sizes, model map and thin entry-point wiring.
"""

from __future__ import annotations

import copy
import importlib
import json
import math
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any

import PIL.Image
from facet_lib import comfyclient
from facet_runner_sdk import Request, Runner

sys.path.insert(0, str(Path(__file__).resolve().parent))
size_helper = importlib.import_module("size_helper")
tile_decode = importlib.import_module("tile_decode")

runner = Runner()

PACKAGE_DIR = Path(__file__).parent

#: The lab's flows, copied from the Grafics lab's ``tools/comfy/``.
FLOW_NAMES = ("z-image-turbo", "flux3-klein", "flux2-klein-4b")
DEFAULT_WORKFLOW = "flux2-klein-4b"
#: The flows an edit uses: reference-guided, no denoise strength. The first
#: needs the FLUX Kommunity licence, the second is Apache-2.0 throughout.
EDIT_FLOW_NAMES = ("flux3-klein-edit", "flux2-klein-img2img")
DEFAULT_EDIT_FLOW = "flux2-klein-img2img"
#: A ComfyUI job waits at least 900 s, plus 2 s per unit of work (a 1280x704
#: frame at one step), capped at 10800 s; past the cap the request is refused.
WAIT_FLOOR_S = 900.0
WAIT_CAP_S = 10800.0
WAIT_BASE_S = 60.0
WAIT_PER_WORK_S = 2.0
WAIT_REFERENCE_PIXELS = 1280 * 704
#: The flows a clip uses: Wan 2.2 TI2V 5B animating what is inside a still.
CLIP_FLOW_NAMES = ("wan22-i2v", "wan22-i2v-fast")
#: The half-time flow whose output is a draft, never a final render.
DRAFT_FLOW = "wan22-i2v-fast"
#: What a draft asset's name carries before its suffix: ``<name>-borrador.mp4``.
DRAFT_SUFFIX = "borrador"
STILL_CAPABILITY = "comfy.still"
EDIT_CAPABILITY = "comfy.edit"
CLIP_CAPABILITY = "comfy.clip"
DEFAULT_WIDTH = 1344
DEFAULT_HEIGHT = 768
DEFAULT_CLIP_WIDTH = 1280
DEFAULT_CLIP_HEIGHT = 704
DEFAULT_CLIP_LENGTH = 49
#: Small wan22 renders stain (colour casts that move with seed and size), so a
#: built-in clip below this pixel count generates at the safe size and is
#: reduced afterwards. 960x576 is exactly the boundary.
SAFE_CLIP_PIXELS = 552960
#: Wan 2.2 TI2V renders 24 fps; verify holds the clip to it.
VIDEO_FPS = 24
VIDEO_FPS_TOLERANCE = 0.01
PULL_FIX = "facet pull comfy"
#: Model id -> the directory of the checkout ComfyUI loads that kind from.
MODEL_DIRS = {
    "z-image-turbo-unet": "models/diffusion_models",
    "z-image-qwen-clip": "models/text_encoders",
    "z-image-vae": "models/vae",
    "flux2-klein-unet": "models/diffusion_models",
    "flux2-qwen-clip": "models/text_encoders",
    "flux3-qwen3vl-clip": "models/text_encoders",
    "flux2-klein-vae": "models/vae",
    "flux3-klein-unet": "models/diffusion_models",
    "flux3-klein-vae": "models/vae",
    "wan2v2-unet": "models/diffusion_models",
    "wan2v2-clip": "models/text_encoders",
    "wan2v2-vae": "models/vae",
    "wan2v2-fastwan-lora": "models/loras",
}
#: Extra reference images beside the piece's source: ``images`` fills the
#: edit flow's ``image2`` to ``image10``; anything more is refused.
MAX_EXTRA_REFERENCES = 9


def _save(
    images: list[dict[str, Any]], name: str, out_dir: Path, draft: bool = False
) -> list[Path]:
    """Download every output beside the piece; one image keeps the plain name.

    A draft names its file ``<name>-borrador`` so a draft never passes for a
    final render.
    """
    saved: list[Path] = []
    marker = f"-{DRAFT_SUFFIX}" if draft else ""
    for index, image in enumerate(images):
        query = urllib.parse.urlencode(
            {key: image[key] for key in ("filename", "subfolder", "type")}
        )
        suffix = Path(str(image["filename"])).suffix or ".png"
        if len(images) == 1:
            stem = f"{name}{marker}{suffix}"
        else:
            stem = f"{name}{marker}-{index + 1}{suffix}"
        target = out_dir / stem
        target.write_bytes(comfyclient.get_bytes(f"/view?{query}"))
        saved.append(target)
    return saved


def _license(manifest: dict[str, Any], flow: dict[str, Any]) -> dict[str, Any]:
    """The receipt's license: the flow's unet row, so the tier travels per asset.

    The capped FLUX Kommunity row and the uncapped Apache-2.0 rows differ
    only here; matching on the unet keeps the capped model capped and the
    uncapped one uncapped, never silently swapped.
    """
    unet = ""
    for body in flow["graph"].values():
        inputs = body.get("inputs") if isinstance(body, dict) else None
        if isinstance(body, dict) and body.get("class_type") == "UNETLoader":
            raw = inputs.get("unet_name") if isinstance(inputs, dict) else None
            unet = str(raw) if isinstance(raw, str) else ""
    for model in manifest.get("models", []):
        if isinstance(model, dict) and Path(str(model.get("path", ""))).name == unet:
            return {
                "model": str(model["id"]),
                "spdx": str(model["spdx"]),
                "commercial_use": bool(model["commercial_use"]),
            }
    raise ValueError(f"the flow loads {unet!r}, which the manifest does not pin")


def _asset(
    entry: dict[str, Any],
    path: Path,
    license: dict[str, Any],
    video: bool = False,
    draft: bool = False,
) -> dict[str, Any]:
    """One record: the values actually used as its params, the seed beside them.

    ``entry`` is the flow params merged with the entry, so the record shows
    the defaults the flow supplied. A still is the ``image`` kind, a clip the
    ``video`` kind with the same measured width and height. A draft clip marks
    its properties so no assembly mistakes it for a final. ``license`` is the
    flow's unet row, so the revenue tier travels with every receipt.
    """
    seed = int(entry["seed"])
    kind, mime = ("video", "video/mp4") if video else ("image", "image/png")
    properties: dict[str, Any] = {
        "width": int(entry.get("width", DEFAULT_CLIP_WIDTH if video else DEFAULT_WIDTH)),
        "height": int(entry.get("height", DEFAULT_CLIP_HEIGHT if video else DEFAULT_HEIGHT)),
        "seed": seed,
    }
    if draft:
        properties["draft"] = True
    return {
        "file": path.name,
        "name": str(entry["name"]),
        "kind": kind,
        "mime": mime,
        "properties": properties,
        "params": dict(entry),
        "seed": seed,
        "inputs": [],
        "license": dict(license),
    }


def _flow_name(capability: str, inputs: dict[str, Any]) -> str:
    """The flow the request asks for, by the capability's ``workflow`` value."""
    if capability == EDIT_CAPABILITY:
        names, fallback = EDIT_FLOW_NAMES, DEFAULT_EDIT_FLOW
    elif capability == CLIP_CAPABILITY:
        names, fallback = CLIP_FLOW_NAMES, CLIP_FLOW_NAMES[0]
    else:
        names, fallback = FLOW_NAMES, DEFAULT_WORKFLOW
    workflow = str(inputs.get("workflow", fallback))
    if workflow not in names:
        raise ValueError(f"unknown workflow: {workflow}")
    return workflow


def _workflow_given(capability: str, inputs: dict[str, Any]) -> bool:
    """Whether the piece names a workflow. Facet fills an edit's default into
    every piece, so the edit default alone never counts as given."""
    workflow = inputs.get("workflow")
    if workflow is None:
        return False
    if capability == EDIT_CAPABILITY:
        return workflow != DEFAULT_EDIT_FLOW
    if capability == STILL_CAPABILITY:
        return workflow != DEFAULT_WORKFLOW
    return True


def _number(values: dict[str, Any], defaults: dict[str, Any], key: str) -> float:
    """The value under ``key`` as a number; a missing or non-numeric one counts
    as the flow's own default for that key."""
    value = values.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        value = defaults.get(key, 1)
    return float(value)


def _wait_seconds(capability: str, flow: dict[str, Any], entry_values: dict[str, Any]) -> float:
    """How long the job may run: grows with the frames, steps and pixels asked.

    The formula is 60 s plus 2 s per unit of work, where a unit is one frame
    at one step at 1280x704. Stills and edits count one frame.
    """
    defaults = flow.get("params") if isinstance(flow.get("params"), dict) else {}
    frames = _number(entry_values, defaults, "length") if capability == CLIP_CAPABILITY else 1.0
    steps = _number(entry_values, defaults, "steps")
    pixels = _number(entry_values, defaults, "width") * _number(entry_values, defaults, "height")
    work = frames * steps * pixels / WAIT_REFERENCE_PIXELS
    need = WAIT_BASE_S + WAIT_PER_WORK_S * work
    if need > WAIT_CAP_S:
        raise ValueError(
            f"this request needs about {round(need)} s, above the {WAIT_CAP_S:.0f} s limit; "
            "ask for fewer frames or steps or a smaller size"
        )
    return max(WAIT_FLOOR_S, need)


def _load_flow(req: Request, inputs: dict[str, Any]) -> tuple[dict[str, Any], bool, dict[str, str]]:
    """The flow to run: the piece's own file, or one of the package's.

    ``flow`` and ``workflow`` are mutually exclusive; a custom flow is never
    a draft, and its record carries the file's path and sha256. A package
    edit's record carries the flow name it used.
    """
    raw = inputs.get("flow")
    if raw is not None and _workflow_given(req.capability, inputs):
        raise ValueError("give either flow or workflow, not both")
    if raw is not None:
        path = comfyclient.flow_path(req)
        return (
            comfyclient.custom_flow(path),
            False,
            {"flow": str(path), "flow_sha256": comfyclient.flow_digest(path)},
        )
    name = _flow_name(req.capability, inputs)
    meta = {"workflow": name} if req.capability == EDIT_CAPABILITY else {}
    return comfyclient.flow(PACKAGE_DIR / "flows", name), name == DRAFT_FLOW, meta


def _source_path(flow: dict[str, Any], inputs: dict[str, Any]) -> Path | None:
    """The piece's reference image, when the flow uploads one."""
    uploads = flow.get("uploads")
    if not isinstance(uploads, list) or "image" not in uploads:
        return None
    source = inputs.get("source")
    if not source:
        raise ValueError("the piece has no source image")
    return Path(str(source))


def _entry_list(inputs: dict[str, Any]) -> list[dict[str, Any]]:
    """The piece's ``image`` array, one dict per entry."""
    raw = inputs.get("image")
    return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []


def _entry_image(req: Request, entry: dict[str, Any]) -> Path:
    """A clip entry's first frame; the core resolves it, this keeps one relative."""
    path = Path(str(entry["image"]))
    return path if path.is_absolute() else req.piece_dir / path


def _piece_path(req: Request, raw: str | Path) -> Path:
    """A piece file as a path: absolute as given, relative to the piece folder otherwise."""
    path = Path(raw)
    return path if path.is_absolute() else req.piece_dir / path


def _starting_inputs(req: Request, entry: dict[str, Any], source: Path | None) -> list[str]:
    """The starting image an asset came from, the way the core's provenance lists it.

    A clip starts from its entry's first frame, an edit from the piece's source
    image; a still has no starting image and keeps an empty list.
    """
    if req.capability == CLIP_CAPABILITY:
        return [str(_piece_path(req, entry["image"]))]
    if req.capability == EDIT_CAPABILITY and source is not None:
        return [str(_piece_path(req, source))]
    return []


def _upload_entry(req: Request, entry: dict[str, Any]) -> str:
    """Upload one clip's first frame; the server's name is what LoadImage wants."""
    source = _entry_image(req, entry)
    uploaded = comfyclient.upload(source)
    print(f"{source.name} uploaded as {uploaded}", flush=True)
    return uploaded


def _is_image_key(key: str) -> bool:
    """A reference placeholder: ``image`` or ``image`` with a number."""
    return key == "image" or (key.startswith("image") and key[5:].isdigit())


def _image_order(key: str) -> tuple[int, int]:
    """``image`` first, then ``image2`` to ``image10`` in number order."""
    return (0, 0) if key == "image" else (1, int(key[5:]))


def _extra_references(req: Request, inputs: dict[str, Any]) -> list[Path]:
    """The piece's ``images`` beside its source: the edit's extra references."""
    raw = inputs.get("images", [])
    paths = [Path(str(item)) for item in raw] if isinstance(raw, list) else []
    if len(paths) > MAX_EXTRA_REFERENCES:
        raise ValueError(f"at most {MAX_EXTRA_REFERENCES} extra images, not {len(paths)}")
    return [path if path.is_absolute() else req.piece_dir / path for path in paths]


def _has_reference_multi(graph: dict[str, Any]) -> bool:
    """Whether the graph gathers its references in one ReferenceMultiLatent."""
    return any(
        isinstance(body, dict) and body.get("class_type") == "ReferenceMultiLatent"
        for body in graph.values()
    )


def _upload_references(
    req: Request, flow: dict[str, Any], inputs: dict[str, Any], source: Path | None
) -> dict[str, str]:
    """The server names for the flow's ``image`` to ``image10`` placeholders.

    The piece's source uploads first; ``images`` fills ``image2`` onward.
    A flow of the older ReferenceLatent chain repeats the first name into the
    placeholders with no file, so every LoadImage it wires reads a file the
    server holds; a ReferenceMultiLatent flow drops those slots instead.
    """
    graph = flow["graph"]
    keys = sorted(
        (key for key in comfyclient.placeholders(graph) if _is_image_key(key)),
        key=_image_order,
    )
    if not keys or source is None:
        return {}
    extra = _extra_references(req, inputs)
    if extra and "image2" not in keys:
        raise ValueError("this flow takes one reference image, not several")
    files = [source, *extra]
    uploaded: dict[str, str] = {}
    for key, path in zip(keys, files, strict=False):
        uploaded[key] = comfyclient.upload(path)
        print(f"{path.name} uploaded as {uploaded[key]}", flush=True)
    if not _has_reference_multi(graph):
        for key in keys:
            uploaded.setdefault(key, uploaded[keys[0]])
    return uploaded


def _slot_of(body: Any) -> str | None:
    """The reference placeholder a LoadImage node reads, e.g. ``image3``; else None."""
    if not isinstance(body, dict) or body.get("class_type") != "LoadImage":
        return None
    inputs = body.get("inputs")
    raw = inputs.get("image") if isinstance(inputs, dict) else None
    if isinstance(raw, str) and raw.startswith("$") and _is_image_key(raw[1:]):
        return raw[1:]
    return None


def _slot_input(key: str) -> str:
    """The ReferenceMultiLatent input a placeholder feeds, as ComfyUI keys it.

    The node's autogrow ``images`` input is keyed ``images.imageN`` in a prompt;
    ``image`` is ``image1``.
    """
    return f"images.image{1 if key == 'image' else key.removeprefix('image')}"


def _drop_reference_input(body: Any, input_name: str) -> None:
    """Remove one image input from a ReferenceMultiLatent node, if it is one."""
    if isinstance(body, dict) and body.get("class_type") == "ReferenceMultiLatent":
        inputs = body.get("inputs")
        if isinstance(inputs, dict):
            inputs.pop(input_name, None)


def _slot_graph(graph: dict[str, Any], given: set[str]) -> dict[str, Any]:
    """The graph without the reference slots the piece leaves unfilled.

    Only a ReferenceMultiLatent graph is trimmed: each unfilled LoadImage is
    removed with the image input it fed, so no link dangles. Any other graph
    comes back unchanged.
    """
    if not _has_reference_multi(graph):
        return graph
    trimmed = copy.deepcopy(graph)
    for name, body in list(trimmed.items()):
        key = _slot_of(body)
        if key is None or key in given:
            continue
        del trimmed[name]
        for node in trimmed.values():
            _drop_reference_input(node, _slot_input(key))
    return trimmed


def _size_edit(
    req: Request, flow: dict[str, Any], entries: list[dict[str, Any]], inputs: dict[str, Any]
) -> None:
    source = _source_path(flow, inputs)
    if source is None:
        raise ValueError("the piece has no source image")
    src_path = source if source.is_absolute() else req.piece_dir / source
    sw, sh = _size(src_path)
    fw, fh = flow["params"]["width"], flow["params"]["height"]
    for entry in entries:
        try:
            w, h = size_helper.compute_size(
                (sw, sh), (fw, fh), (entry.get("width"), entry.get("height"))
            )
        except ValueError as exc:
            raise RuntimeError(f"runner_failed: {exc}") from exc
        entry["width"], entry["height"] = w, h


def _entry_size(entry_values: dict[str, Any]) -> tuple[int, int]:
    return int(entry_values.get("width", 0)), int(entry_values.get("height", 0))


def _clip_frames(entry_values: dict[str, Any]) -> int:
    return int(entry_values.get("length", DEFAULT_CLIP_LENGTH))


def _check_clip_size(capability: str, inputs: dict[str, Any], entry_values: dict[str, Any]) -> None:
    """Refuse a built-in clip above the tested maximum, before any server contact."""
    if capability != CLIP_CAPABILITY or inputs.get("flow") is not None:
        return
    if not tile_decode.amd_wsl2():
        return
    width, height = _entry_size(entry_values)
    frames = _clip_frames(entry_values)
    if tile_decode.clip_over_limit(width, height, frames):
        raise RuntimeError("runner_failed: " + tile_decode.clip_limit_msg(width, height, frames))


def _tile_clip(
    graph: dict[str, Any], entry_values: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    width, height = _entry_size(entry_values)
    frames = _clip_frames(entry_values)
    if not tile_decode.clip_applies(width, height, frames, tile_decode.amd_wsl2()):
        return graph, tile_decode.record(False)
    print(
        f"decoding in tiles (AMD under WSL2, {width}x{height}, {frames} frames)",
        file=sys.stderr,
        flush=True,
    )
    temporal = tile_decode.clip_temporal_size(frames)
    tiled = tile_decode.tiled_graph(
        graph,
        tile_decode.CLIP_TILE_SIZE,
        tile_decode.CLIP_OVERLAP,
        temporal,
        tile_decode.CLIP_TEMPORAL_OVERLAP,
    )
    return tiled, tile_decode.record(True, temporal)


def _tile_graph(
    graph: dict[str, Any], inputs: dict[str, Any], capability: str, entry_values: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The graph to submit and its record fields: tiled on AMD under WSL2.

    A person's own ``flow`` is never rewritten. A built clip tiles above
    832x480 or 49 frames; a still or an edit tiles above 1280x1280.
    Prints one line to stderr when tiling applies.
    """
    if inputs.get("flow") is not None:
        return graph, tile_decode.record(False)
    if capability == CLIP_CAPABILITY:
        return _tile_clip(graph, entry_values)
    width, height = _entry_size(entry_values)
    if not tile_decode.applies(width, height, tile_decode.amd_wsl2()):
        return graph, tile_decode.record(False)
    print(
        f"decoding in tiles (AMD under WSL2, {width}x{height})",
        file=sys.stderr,
        flush=True,
    )
    return tile_decode.tiled_graph(graph), tile_decode.record(True)


def _safe_clip_size(width: int, height: int) -> tuple[int, int]:
    """The size a built-in wan22 clip generates at.

    Below the safe pixel count the requested size grows by the square root of
    the ratio, each side up to a multiple of 64; at or above it nothing changes.
    """
    if width * height >= SAFE_CLIP_PIXELS:
        return width, height
    scale = math.sqrt(SAFE_CLIP_PIXELS / (width * height))
    return math.ceil(width * scale / 64) * 64, math.ceil(height * scale / 64) * 64


def _size_clip(
    req: Request,
    flow: dict[str, Any],
    entries: list[dict[str, Any]],
    inputs: dict[str, Any],
) -> list[tuple[int, int]]:
    """Size every clip entry, returning the requested size per entry in order.

    A built-in wan22 entry generates at the safe size; the returned sizes stay
    the requested, final ones for the record and the reduce. A person's own
    flow is never rewritten: requested and generated are the same.
    """
    fw, fh = flow["params"]["width"], flow["params"]["height"]
    custom = inputs.get("flow") is not None
    requested: list[tuple[int, int]] = []
    for entry in entries:
        sw, sh = _size(_entry_image(req, entry))
        try:
            w, h = size_helper.compute_size(
                (sw, sh), (fw, fh), (entry.get("width"), entry.get("height"))
            )
        except ValueError as exc:
            raise RuntimeError(f"runner_failed: {exc}") from exc
        requested.append((w, h))
        if not custom:
            w, h = _safe_clip_size(w, h)
        entry["width"], entry["height"] = w, h
    return requested


def _preflight_sizes(
    req: Request, flow: dict[str, Any], entries: list[dict[str, Any]], inputs: dict[str, Any]
) -> list[tuple[int, int]] | None:
    """The source-aspect check before any server contact: edit and clip sizes now.

    The mismatch error is pure arithmetic on the source image and the given
    size, so it runs here — right after the flow loads, before the checkout,
    the uploads and every submit — instead of after the server started. For a
    clip the requested, final sizes come back per entry, in order.
    """
    if req.capability == EDIT_CAPABILITY:
        _size_edit(req, flow, entries, inputs)
        return None
    if req.capability == CLIP_CAPABILITY:
        return _size_clip(req, flow, entries, inputs)
    return None


def _reduce_command(source: Path, target: Path, width: int, height: int) -> list[str]:
    """The FFmpeg argv reducing a generated clip to the exact requested size.

    Scale-to-cover grows the frame until it covers the size, then a centred
    crop cuts it: the file ends at exactly the size with no stretch. The codec,
    pixel format and frame rate stay today's output.
    """
    return [
        comfyclient.ffmpeg_exe(),
        "-nostdin",
        "-hide_banner",
        "-y",
        "-i",
        str(source),
        "-vf",
        f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(VIDEO_FPS),
        str(target),
    ]


def _reduce_clip(path: Path, width: int, height: int) -> None:
    """Reduce a generated clip in place to exactly the requested size.

    A failure leaves the generated file untouched and raises, so no half
    record ever points at a missing clip.
    """
    full = path.with_name(f"{path.stem}-full{path.suffix}")
    path.rename(full)
    try:
        done = subprocess.run(
            _reduce_command(full, path, width, height),
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        full.replace(path)
        raise RuntimeError(f"runner_failed: ffmpeg could not reduce the clip: {exc}") from exc
    if done.returncode != 0:
        full.replace(path)
        raise RuntimeError(
            f"runner_failed: ffmpeg could not reduce the clip: {done.stderr.strip()}"
        )
    full.unlink()


def _record_clip_size(
    asset: dict[str, Any],
    entry_values: dict[str, Any],
    final: tuple[int, int],
    path: Path,
) -> None:
    """Point one clip asset at its requested, final size, reducing when needed.

    The params carry the generated size beside the final one (equal when
    nothing was reduced); the properties and the file itself are the final
    size, and a reduction prints one stderr line.
    """
    generated = (int(entry_values["width"]), int(entry_values["height"]))
    asset["params"]["generated_width"] = generated[0]
    asset["params"]["generated_height"] = generated[1]
    asset["params"]["width"], asset["params"]["height"] = final
    asset["properties"]["width"], asset["properties"]["height"] = final
    if generated != final:
        _reduce_clip(path, final[0], final[1])
        print(
            f"generated at {generated[0]}x{generated[1]} and reduced to {final[0]}x{final[1]}",
            file=sys.stderr,
            flush=True,
        )


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    if req.capability not in (STILL_CAPABILITY, EDIT_CAPABILITY, CLIP_CAPABILITY):
        raise ValueError(f"unknown capability: {req.capability}")
    inputs = dict(req.inputs)
    entries = _entry_list(inputs)
    if not entries:
        raise ValueError("the piece has no image entries")
    video = req.capability == CLIP_CAPABILITY
    manifest = comfyclient.manifest(PACKAGE_DIR)
    flow, draft, meta = _load_flow(req, inputs)
    requested_sizes = _preflight_sizes(req, flow, entries, inputs)
    planned = [comfyclient.values(flow, entry) for entry in entries]
    for entry_values in planned:
        _check_clip_size(req.capability, inputs, entry_values)
    allowed = comfyclient.model_files(manifest)
    for entry_values in planned:
        comfyclient.check_models(flow["graph"], entry_values, allowed)
    waits = [_wait_seconds(req.capability, flow, values) for values in planned]
    source = None if video else _source_path(flow, inputs)
    uploads = {} if video else _upload_references(req, flow, inputs, source)
    comfyclient.link_models(req, comfyclient.checkout(manifest, PULL_FIX), MODEL_DIRS)
    license = _license(manifest, flow)
    assets: list[dict[str, Any]] = []
    for index, (entry, entry_values, wait) in enumerate(zip(entries, planned, waits, strict=True)):
        if video:
            entry_values["image"] = _upload_entry(req, entry)
        else:
            entry_values.update(uploads)
        graph = _slot_graph(flow["graph"], set(uploads))
        graph, tile_fields = _tile_graph(graph, inputs, req.capability, entry_values)
        graph = comfyclient.fill(graph, entry_values)
        found = comfyclient.images(comfyclient.history(comfyclient.submit(graph), timeout_s=wait))
        for path in _save(found, str(entry["name"]), req.out_dir, draft):
            print(f"{path.name} ok", flush=True)
            asset = _asset({**entry_values, **meta}, path, license, video, draft)
            asset["inputs"] = _starting_inputs(req, entry, source)
            asset["properties"] = {**asset["properties"], **tile_fields}
            if requested_sizes is not None:
                _record_clip_size(asset, entry_values, requested_sizes[index], path)
            assets.append(asset)
    return {"tool": comfyclient.tool(manifest), "assets": assets}


def _entries(req: Request) -> dict[str, dict[str, Any]]:
    """The image entries by name: the piece's list, or one record's params.

    ``run`` and its verify get the piece's ``image`` array; ``facet check``
    and ``facet preview`` pass the record's params for one asset, which are
    the entry itself.
    """
    raw = dict(req.inputs).get("image")
    items = raw if isinstance(raw, list) else [req.inputs]
    return {str(item.get("name")): item for item in items if isinstance(item, dict)}


def _entry_for(entries: dict[str, dict[str, Any]], path: Path) -> dict[str, Any]:
    """The entry that produced ``path``: its own name, else the first entry."""
    for name, entry in entries.items():
        if path.stem == name or path.stem.startswith(f"{name}-"):
            return entry
    return next(iter(entries.values()), {})


def _size(path: Path) -> tuple[int, int]:
    with PIL.Image.open(path) as image:
        width, height = image.size
    return int(width), int(height)


def _expected_from_source(
    flow: dict[str, Any], source: Path, entry: dict[str, Any]
) -> tuple[int, int] | None:
    """The size the helper picks for this entry, or None when it cannot be read."""
    try:
        width, height = _size(source)
        frame = (int(flow["params"]["width"]), int(flow["params"]["height"]))
        return size_helper.compute_size(
            (width, height), frame, (entry.get("width"), entry.get("height"))
        )
    except (OSError, ValueError):
        return None


def _verify_source(
    req: Request, inputs: dict[str, Any], flow: dict[str, Any] | None, entry: dict[str, Any]
) -> Path | None:
    """The image this asset was sized from, when verify still has it.

    A fresh run hands verify the piece's inputs; ``facet check`` hands it one
    record's params, whose source is not among them any more.
    """
    if flow is None:
        return None
    if req.capability == CLIP_CAPABILITY:
        return _entry_image(req, entry)
    try:
        source = _source_path(flow, inputs)
    except ValueError:
        return None
    if source is None:
        return None
    return source if source.is_absolute() else req.piece_dir / source


def _expected_size(
    req: Request,
    inputs: dict[str, Any],
    flow: dict[str, Any] | None,
    entry: dict[str, Any],
    fallback: tuple[int, int],
) -> tuple[int, int]:
    """The size to hold the output to: the source's, else the record's own.

    ``run`` writes the size it used into the record's params, so the record
    answers for ``facet check`` when the source is gone.
    """
    source = _verify_source(req, inputs, flow, entry)
    if flow is not None and source is not None:
        computed = _expected_from_source(flow, source, entry)
        if computed is not None:
            return computed
    width, height = entry.get("width"), entry.get("height")
    if width is not None and height is not None:
        return int(width), int(height)
    return fallback


def _verify_video(
    req: Request, inputs: dict[str, Any], flow: dict[str, Any] | None, entries, path: Path
) -> dict[str, Any]:
    """The MP4 opens, at the entry's size, 24 fps and the entry's frame count."""
    entry = _entry_for(entries, path)
    width, height = _expected_size(
        req, inputs, flow, entry, (DEFAULT_CLIP_WIDTH, DEFAULT_CLIP_HEIGHT)
    )
    thresholds: dict[str, Any] = {
        "width": width,
        "height": height,
        "fps": VIDEO_FPS,
        "frames": int(entry.get("length", DEFAULT_CLIP_LENGTH)),
    }
    return comfyclient.verify_video(path, thresholds, VIDEO_FPS_TOLERANCE)


def _verify_asset(
    req: Request,
    inputs: dict[str, Any],
    flow: dict[str, Any] | None,
    entries: dict[str, dict[str, Any]],
    path: Path,
) -> dict[str, Any]:
    """A clip's MP4 is probed with FFmpeg; a still's PNG with Pillow."""
    if req.capability == CLIP_CAPABILITY:
        return _verify_video(req, inputs, flow, entries, path)
    entry = _entry_for(entries, path)
    expected_width, expected_height = _expected_size(
        req, inputs, flow, entry, (DEFAULT_WIDTH, DEFAULT_HEIGHT)
    )
    thresholds = {"width": expected_width, "height": expected_height}
    try:
        width, height = _size(path)
    except OSError as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": thresholds,
            "verifier": "pillow",
        }
    passed = width == expected_width and height == expected_height
    return {
        "file": path.name,
        "passed": passed,
        "metrics": {"width": width, "height": height},
        "thresholds": thresholds,
        "verifier": "pillow",
    }


def _verify_flow(req: Request, inputs: dict[str, Any]) -> dict[str, Any] | None:
    """The flow a verify sizes against: only an edit or a clip has one."""
    if req.capability not in (EDIT_CAPABILITY, CLIP_CAPABILITY):
        return None
    try:
        flow, _draft, _meta = _load_flow(req, inputs)
    except (OSError, ValueError):
        return None
    return flow


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    inputs = dict(req.inputs)
    entries = _entries(req)
    flow = _verify_flow(req, inputs)
    return {"assets": [_verify_asset(req, inputs, flow, entries, path) for path in req.assets]}


def _preview_data(entry: dict[str, Any], path: Path) -> dict[str, Any]:
    """The image schema's fields, with the size measured from the PNG."""
    width, height = _size(path)
    name = str(entry.get("name", path.stem))
    seed = int(entry.get("seed", 0))
    return {
        "preview": 1,
        "kind": "image",
        "summary": f"{name} · {width}×{height} · seed {seed}",
        "name": name,
        "prompt": str(entry.get("prompt", "")),
        "seed": seed,
        "width": width,
        "height": height,
    }


def _preview_video(entry: dict[str, Any], path: Path) -> dict[str, Any]:
    """The video schema's fields, with the probe's measurements of the MP4."""
    probe = comfyclient.probe_video(path)
    name = str(entry.get("name", path.stem))
    seed = int(entry.get("seed", 0))
    fps = int(round(float(probe["fps"])))
    summary = (
        f"{name} · {probe['width']}×{probe['height']} · "
        f"{probe['frames']} frames · {fps} fps · seed {seed}"
    )
    return {
        "preview": 1,
        "kind": "video",
        "summary": summary,
        "name": name,
        "prompt": str(entry.get("prompt", "")),
        "seed": seed,
        "width": probe["width"],
        "height": probe["height"],
        "length": probe["frames"],
        "fps": fps,
    }


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    entries = _entries(req)
    video = req.capability == CLIP_CAPABILITY
    results: list[dict[str, Any]] = []
    for path in req.assets:
        entry = _entry_for(entries, path)
        data = _preview_video(entry, path) if video else _preview_data(entry, path)
        preview_name = f"{path.name}.preview.json"
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
        results.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": results}


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    manifest = comfyclient.manifest(PACKAGE_DIR)
    checks = [
        comfyclient.doctor_gpu(),
        comfyclient.doctor_gpu_free(),
        comfyclient.doctor_models(req, manifest, PULL_FIX),
        comfyclient.doctor_licenses(manifest),
        comfyclient.doctor_checkout(manifest, PULL_FIX),
    ]
    if req.depth == "full":
        checks.append(comfyclient.doctor_server())
    return {"checks": checks}


runner.main()
