"""The comfy-xl package runner: stills, edits and clips with ComfyUI.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull). ``run`` links facet's models into the pinned ComfyUI
checkout, fills the selected flow's graph and downloads the PNGs (or the MP4
of a clip) it produced; an edit flow uploads the piece's reference image
first and a clip uploads each entry's first frame, filling ``$image`` with
the name the server answered; ``verify`` opens every PNG with Pillow (and
every clip with FFmpeg) and checks its pixel size (and its resolution, frame
rate and frame count); ``preview`` writes the preview file of the asset's
kind; ``doctor`` checks the GPU, the models and the checkout at ``quick`` and
probes the server at ``full``.

ComfyUI itself is a ``[engine.server]``: facet clones the pinned revision,
builds its venv and starts ``main.py`` for the duration of the verb, passing
the free port and the base URL through ``{{port}}`` and ``FACET_SERVER_URL``.

The package-agnostic ComfyUI client (server calls, flows, video probe and
doctor checks) lives in the registry's shared module ``comfyclient``,
pulled into the environment as ``facet_lib.comfyclient``; this runner keeps
only comfy-xl's flows, sizes, model map and thin entry-point wiring.
"""

from __future__ import annotations

import importlib
import json
import sys
import urllib.parse
from pathlib import Path
from typing import Any

import PIL.Image
from facet_lib import comfyclient
from facet_runner_sdk import Request, Runner

sys.path.insert(0, str(Path(__file__).resolve().parent))
size_helper = importlib.import_module("size_helper")
split_two_servers = importlib.import_module("split_two_servers")

runner = Runner()

PACKAGE_DIR = Path(__file__).parent

#: The lab's 24 GB flows: Z-Image base at full precision.
FLOW_NAMES = ("z-image",)
DEFAULT_WORKFLOW = "z-image"
#: The one flow an edit uses: reference-guided, no denoise strength.
EDIT_FLOW = "qwen-image-edit"
#: The flows a clip uses: Wan 2.2 I2V 14B animating what is inside a still
#: (the default), its draft variant, and LTX-2.5 22B with synchronized audio
#: (non-commercial above US$10M/yr revenue; never picked by default).
CLIP_FLOW_NAMES = ("wan22-i2v-14b", "wan22-i2v-14b-fast", "ltx-2.5")
#: The flows for SeedVR2 diffusion restoration of stills and videos.
RESTORE_FLOW_NAMES = ("seedvr2",)
RESTORE_CLIP_FLOW_NAMES = ("seedvr2-video",)
#: The half-time flow whose output is a draft, never a final render.
DRAFT_FLOW = "wan22-i2v-14b-fast"
#: What a draft asset's name carries before its suffix: ``<name>-borrador.mp4``.
DRAFT_SUFFIX = "borrador"
STILL_CAPABILITY = "comfy-xl.still"
EDIT_CAPABILITY = "comfy-xl.edit"
CLIP_CAPABILITY = "comfy-xl.clip"
RESTORE_CAPABILITY = "comfy-xl.restore"
RESTORE_CLIP_CAPABILITY = "comfy-xl.restore-clip"
CAPABILITIES = (
    STILL_CAPABILITY,
    EDIT_CAPABILITY,
    CLIP_CAPABILITY,
    RESTORE_CAPABILITY,
    RESTORE_CLIP_CAPABILITY,
)
VIDEO_CAPABILITIES = (CLIP_CAPABILITY, RESTORE_CLIP_CAPABILITY)
CAPABILITY_FLOWS: dict[str, tuple[tuple[str, ...], str]] = {
    STILL_CAPABILITY: (FLOW_NAMES, DEFAULT_WORKFLOW),
    CLIP_CAPABILITY: (CLIP_FLOW_NAMES, CLIP_FLOW_NAMES[0]),
    RESTORE_CAPABILITY: (RESTORE_FLOW_NAMES, RESTORE_FLOW_NAMES[0]),
    RESTORE_CLIP_CAPABILITY: (RESTORE_CLIP_FLOW_NAMES, RESTORE_CLIP_FLOW_NAMES[0]),
}
#: SeedVR2 requires at least 18 GB VRAM; doctor names RelayVSR X2 below that.
SEEDVR2_MIN_VRAM_GB = 18
MIB_PER_GIB = 1024.0
RELAYVSR_FALLBACK = "RelayVSR X2"
#: LTX-2.5 needs 24 to 32 GB VRAM; below 24 doctor names the Wan 2.2 fallback.
LTX25_MIN_VRAM_GB = 24
LTX25_RECOMMENDED_VRAM_GB = 32
WAN_FALLBACK = "wan22-i2v-14b"
#: The fix doctor names for the LTX-2.x Community License's capped weights.
LTX25_CAPPED_FIX = (
    "commercial use of the capped LTX-2.x Community models needs under US$10M/yr "
    "revenue (LTX-2.x Community License); for uncapped commercial use pick workflow "
    f'"{WAN_FALLBACK}"'
)
DEFAULT_WIDTH = 1344
DEFAULT_HEIGHT = 768
DEFAULT_CLIP_WIDTH = 1280
DEFAULT_CLIP_HEIGHT = 704
DEFAULT_CLIP_LENGTH = 49
#: Wan 2.2 I2V 14B renders 24 fps; verify holds the clip to it.
VIDEO_FPS = 24
VIDEO_FPS_TOLERANCE = 0.01
#: Edit verify compares thumbnails of this size for identity.
EDIT_COMPARE_SIZE = (64, 64)
#: The minimum identity score for an edit to pass.
EDIT_MIN_IDENTITY = 0.6
#: The maximum pixel value, for normalising the identity score.
PIXEL_MAX = 255.0
#: Decimals in the reported aspect error and identity score.
METRIC_DIGITS = 4
PULL_FIX = "facet pull comfy-xl"
#: Model id -> the directory of the checkout ComfyUI loads that kind from.
MODEL_DIRS = {
    "z-image-unet": "models/diffusion_models",
    "z-image-base-qwen-clip": "models/text_encoders",
    "z-image-base-vae": "models/vae",
    "wan14b-high-unet": "models/diffusion_models",
    "wan14b-low-unet": "models/diffusion_models",
    "wan14b-clip": "models/text_encoders",
    "wan14b-vae": "models/vae",
    "wan14b-lightx2v-high": "models/loras",
    "wan14b-lightx2v-low": "models/loras",
    "qwen-edit-unet": "models/diffusion_models",
    "qwen-edit-clip": "models/text_encoders",
    "qwen-edit-vae": "models/vae",
    "seedvr2-unet": "models/diffusion_models",
    "seedvr2-vae": "models/vae",
    "ltx25-unet": "models/diffusion_models",
    "ltx25-clip": "models/text_encoders",
    "ltx25-video-vae": "models/vae",
    "ltx25-audio-vae": "models/vae",
}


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


def _license_record(model: dict[str, Any]) -> dict[str, Any]:
    """One manifest model row as an asset's ``license`` record."""
    license_info: dict[str, Any] = {
        "model": str(model["id"]),
        "spdx": str(model["spdx"]),
        "commercial_use": bool(model["commercial_use"]),
    }
    if model.get("terms_url"):
        license_info["terms_url"] = str(model["terms_url"])
    return license_info


def _license(manifest: dict[str, Any], flow: dict[str, Any]) -> dict[str, Any]:
    """The asset's license: a capped model anywhere in the graph wins over the unet.

    Matching on the first ``UNETLoader`` keeps the flow's own model pinned
    to the manifest row that carries its license; if a custom flow pairs an
    uncapped unet with a non-commercial weight elsewhere in the graph, the
    capped row travels with the receipt instead.
    """
    by_name = {
        Path(str(model.get("path", ""))).name: model
        for model in manifest.get("models", [])
        if isinstance(model, dict) and model.get("path")
    }
    unet = ""
    for body in flow["graph"].values():
        if isinstance(body, dict) and body.get("class_type") == "UNETLoader":
            inputs = body.get("inputs")
            raw = inputs.get("unet_name") if isinstance(inputs, dict) else None
            unet = str(raw) if isinstance(raw, str) else ""
            break
    primary = by_name.get(unet)
    if primary is None:
        raise ValueError(f"the flow loads {unet!r}, which the manifest does not pin")
    if not primary.get("commercial_use", True):
        return _license_record(primary)
    for _key, raw in comfyclient.model_inputs(flow["graph"]):
        other = by_name.get(raw) if isinstance(raw, str) else None
        if other is not None and not other.get("commercial_use", True):
            return _license_record(other)
    return _license_record(primary)


def _asset(
    entry: dict[str, Any],
    path: Path,
    license_info: dict[str, Any],
    video: bool = False,
    draft: bool = False,
) -> dict[str, Any]:
    """One record: the values actually used as its params, the seed beside them.

    ``entry`` is the flow params merged with the entry, so the record shows
    the defaults the flow supplied. A still is the ``image`` kind, a clip the
    ``video`` kind with the same measured width and height. A draft clip marks
    its properties so no assembly mistakes it for a final.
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
        "license": dict(license_info),
    }


def _flow_name(capability: str, inputs: dict[str, Any]) -> str:
    """The flow the request asks for: an edit is always the img2img one."""
    if capability == EDIT_CAPABILITY:
        return EDIT_FLOW
    names, fallback = CAPABILITY_FLOWS.get(capability, (FLOW_NAMES, DEFAULT_WORKFLOW))
    workflow = str(inputs.get("workflow", fallback))
    if workflow not in names:
        raise ValueError(f"unknown workflow: {workflow}")
    return workflow


def _load_flow(req: Request, inputs: dict[str, Any]) -> tuple[dict[str, Any], bool, dict[str, str]]:
    """The flow to run: the piece's own file, or one of the package's.

    ``flow`` and ``workflow`` are mutually exclusive; a custom flow is never
    a draft, and its record carries the file's path and sha256.
    """
    raw = inputs.get("flow")
    if raw is not None and inputs.get("workflow") is not None:
        raise ValueError("give either flow or workflow, not both")
    if raw is not None:
        path = comfyclient.flow_path(req)
        return (
            comfyclient.custom_flow(path),
            False,
            {"flow": str(path), "flow_sha256": comfyclient.flow_digest(path)},
        )
    name = _flow_name(req.capability, inputs)
    return comfyclient.flow(PACKAGE_DIR / "flows", name), name == DRAFT_FLOW, {}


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


def _upload_entry(req: Request, entry: dict[str, Any]) -> str:
    """Upload one clip's first frame; the server's name is what LoadImage wants."""
    source = _entry_image(req, entry)
    uploaded = comfyclient.upload(source)
    print(f"{source.name} uploaded as {uploaded}", flush=True)
    return uploaded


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


def _size_clip(req: Request, flow: dict[str, Any], entries: list[dict[str, Any]]) -> None:
    fw, fh = flow["params"]["width"], flow["params"]["height"]
    for entry in entries:
        sw, sh = _size(_entry_image(req, entry))
        try:
            w, h = size_helper.compute_size(
                (sw, sh), (fw, fh), (entry.get("width"), entry.get("height"))
            )
        except ValueError as exc:
            raise RuntimeError(f"runner_failed: {exc}") from exc
        entry["width"], entry["height"] = w, h


def _size_restore(
    req: Request, flow: dict[str, Any], entries: list[dict[str, Any]], inputs: dict[str, Any]
) -> None:
    """Size restoration entries from the degraded image or video source."""
    if req.capability == RESTORE_CAPABILITY:
        _size_edit(req, flow, entries, inputs)
        return
    fw, fh = flow["params"]["width"], flow["params"]["height"]
    for entry in entries:
        probe = comfyclient.probe_video(_entry_image(req, entry))
        sw, sh = int(probe["width"]), int(probe["height"])
        try:
            w, h = size_helper.compute_size(
                (sw, sh), (fw, fh), (entry.get("width"), entry.get("height"))
            )
        except ValueError as exc:
            raise RuntimeError(f"runner_failed: {exc}") from exc
        entry["width"], entry["height"] = w, h


def _size_entries(
    req: Request, flow: dict[str, Any], entries: list[dict[str, Any]], inputs: dict[str, Any]
) -> None:
    """Populate width/height for capabilities that derive size from their source."""
    if req.capability == EDIT_CAPABILITY:
        _size_edit(req, flow, entries, inputs)
    elif req.capability == CLIP_CAPABILITY:
        _size_clip(req, flow, entries)
    elif req.capability in (RESTORE_CAPABILITY, RESTORE_CLIP_CAPABILITY):
        _size_restore(req, flow, entries, inputs)


def _resolve_source(req: Request, flow: dict[str, Any], inputs: dict[str, Any]) -> Path | None:
    """Piece-level source image resolved against ``piece_dir`` when relative."""
    source = _source_path(flow, inputs)
    if source is None:
        return None
    return source if source.is_absolute() else req.piece_dir / source


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    if req.capability not in CAPABILITIES:
        raise ValueError(f"unknown capability: {req.capability}")
    inputs = dict(req.inputs)
    entries = _entry_list(inputs)
    if not entries:
        raise ValueError("the piece has no image entries")
    video = req.capability in VIDEO_CAPABILITIES
    manifest = comfyclient.manifest(PACKAGE_DIR)
    flow, draft, meta = _load_flow(req, inputs)
    _size_entries(req, flow, entries, inputs)
    planned = [comfyclient.values(flow, entry) for entry in entries]
    allowed = comfyclient.model_files(manifest)
    for entry_values in planned:
        comfyclient.check_models(flow["graph"], entry_values, allowed)
    license_info = _license(manifest, flow)
    source = None if video else _resolve_source(req, flow, inputs)
    custom = inputs.get("flow") is not None
    workflow_name = "" if custom else _flow_name(req.capability, inputs)
    split = split_two_servers.is_split_run(req.capability, custom, workflow_name)
    checkout_dir = comfyclient.checkout(manifest, PULL_FIX)
    comfyclient.link_models(req, checkout_dir, MODEL_DIRS)
    uploaded = comfyclient.upload(source) if source is not None else ""
    if source is not None:
        print(f"{source.name} uploaded as {uploaded}", flush=True)
    assets: list[dict[str, Any]] = []
    for entry, entry_values in zip(entries, planned, strict=True):
        if video:
            uploaded = _upload_entry(req, entry)
        if source is not None or video:
            entry_values["image"] = uploaded
        if split:
            entry_values["split_in_two_servers"] = True
            found = split_two_servers.run_split_clip(
                entry_values,
                flow,
                split_two_servers.Context(manifest=manifest, checkout=checkout_dir),
            )
        else:
            graph = comfyclient.fill(flow["graph"], entry_values)
            found = comfyclient.images(comfyclient.history(comfyclient.submit(graph)))
        for path in _save(found, str(entry["name"]), req.out_dir, draft):
            print(f"{path.name} ok", flush=True)
            assets.append(_asset({**entry_values, **meta}, path, license_info, video, draft))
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
    flow: dict[str, Any], source: Path, entry: dict[str, Any], video_source: bool = False
) -> tuple[int, int] | None:
    """The size the helper picks for this entry, or None when it cannot be read."""
    try:
        if video_source:
            probe = comfyclient.probe_video(source)
            width, height = int(probe["width"]), int(probe["height"])
        else:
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
    if req.capability in VIDEO_CAPABILITIES:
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
        computed = _expected_from_source(
            flow, source, entry, req.capability == RESTORE_CLIP_CAPABILITY
        )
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


def _identity_score(src: Path, path: Path) -> float:
    """How alike two images look: one minus the mean thumbnail difference."""
    with PIL.Image.open(src) as first:
        small_src = first.convert("L").resize(EDIT_COMPARE_SIZE, PIL.Image.BILINEAR)
    with PIL.Image.open(path) as second:
        small_dst = second.convert("L").resize(EDIT_COMPARE_SIZE, PIL.Image.BILINEAR)
    raw_src, raw_dst = small_src.tobytes(), small_dst.tobytes()
    total = sum(abs(a - b) for a, b in zip(raw_src, raw_dst, strict=True))
    return round(1 - total / (PIXEL_MAX * len(raw_src)), METRIC_DIGITS)


def _verify_edit(src: Path, path: Path, expected: tuple[int, int]) -> dict[str, Any]:
    """An edit keeps its geometry and identity: size, aspect and likeness."""
    expected_width, expected_height = expected
    thresholds: dict[str, Any] = {
        "width": expected_width,
        "height": expected_height,
        "max_aspect_error": size_helper.ASPECT_TOLERANCE,
        "min_identity": EDIT_MIN_IDENTITY,
    }
    try:
        with PIL.Image.open(src) as image:
            source_width, source_height = image.size
        with PIL.Image.open(path) as image:
            width, height = image.size
        identity = _identity_score(src, path)
    except OSError as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": thresholds,
            "verifier": "pillow",
        }
    aspect_error = round(
        abs(width / height - source_width / source_height) / (source_width / source_height),
        METRIC_DIGITS,
    )
    passed = (
        width == expected_width
        and height == expected_height
        and aspect_error <= size_helper.ASPECT_TOLERANCE
        and identity >= EDIT_MIN_IDENTITY
    )
    return {
        "file": path.name,
        "passed": passed,
        "metrics": {
            "width": width,
            "height": height,
            "aspect_error": aspect_error,
            "identity": identity,
        },
        "thresholds": thresholds,
        "verifier": "pillow",
    }


def _verify_asset(
    req: Request,
    inputs: dict[str, Any],
    flow: dict[str, Any] | None,
    entries: dict[str, dict[str, Any]],
    path: Path,
) -> dict[str, Any]:
    """A clip's MP4 is probed with FFmpeg; a still's PNG with Pillow."""
    if req.capability in VIDEO_CAPABILITIES:
        return _verify_video(req, inputs, flow, entries, path)
    entry = _entry_for(entries, path)
    if req.capability == EDIT_CAPABILITY:
        source = _verify_source(req, inputs, flow, entry)
        if source is not None and source.is_file():
            expected = _expected_size(req, inputs, flow, entry, (DEFAULT_WIDTH, DEFAULT_HEIGHT))
            return _verify_edit(source, path, expected)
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
    """The flow a verify sizes against: edit, clip and restore capabilities."""
    if req.capability not in (
        EDIT_CAPABILITY,
        CLIP_CAPABILITY,
        RESTORE_CAPABILITY,
        RESTORE_CLIP_CAPABILITY,
    ):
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
    video = req.capability in VIDEO_CAPABILITIES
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


def _read_gpu_vram_gb() -> tuple[float | None, str | None]:
    """The first GPU's total VRAM in GB, and its raw nvidia-smi line.

    The line is ``None`` when nvidia-smi fails, and the GB figure is ``None``
    when the line does not parse.
    """
    done = comfyclient.nvidia_smi("--query-gpu=memory.total", "--format=csv,noheader,nounits")
    if done is None or done.returncode != 0:
        return None, None
    first = next((line.strip() for line in done.stdout.splitlines() if line.strip()), "")
    try:
        total_mib = float(first.split(",")[0].strip())
    except (ValueError, IndexError):
        return None, first
    return total_mib / MIB_PER_GIB, first


def _doctor_restore_vram() -> dict[str, Any]:
    """SeedVR2 requires at least 18 GB VRAM; below that doctor names RelayVSR X2."""
    total_gb, first = _read_gpu_vram_gb()
    if first is None:
        return comfyclient.check(
            "restore_vram",
            False,
            f"cannot read GPU VRAM; SeedVR2 requires at least {SEEDVR2_MIN_VRAM_GB} GB VRAM "
            f"(fallback: {RELAYVSR_FALLBACK})",
            f"use {RELAYVSR_FALLBACK} below {SEEDVR2_MIN_VRAM_GB} GB VRAM or fix nvidia-smi",
        )
    if total_gb is None:
        return comfyclient.check(
            "restore_vram",
            False,
            f"unreadable GPU VRAM {first!r}; SeedVR2 requires at least {SEEDVR2_MIN_VRAM_GB} GB "
            f"VRAM (fallback: {RELAYVSR_FALLBACK})",
            f"use {RELAYVSR_FALLBACK} below {SEEDVR2_MIN_VRAM_GB} GB VRAM or check nvidia-smi",
        )
    ok = total_gb >= SEEDVR2_MIN_VRAM_GB
    if ok:
        return comfyclient.check(
            "restore_vram",
            True,
            f"{total_gb:.1f} GB VRAM meets SeedVR2 minimum ({SEEDVR2_MIN_VRAM_GB} GB)",
        )
    return comfyclient.check(
        "restore_vram",
        False,
        f"{total_gb:.1f} GB VRAM is below SeedVR2 minimum ({SEEDVR2_MIN_VRAM_GB} GB); "
        f"fall back to {RELAYVSR_FALLBACK}",
        f"SeedVR2 requires at least {SEEDVR2_MIN_VRAM_GB} GB VRAM (no silent OOM); "
        f"use {RELAYVSR_FALLBACK} instead",
    )


def _doctor_ltx_vram() -> dict[str, Any]:
    """LTX-2.5 needs 24 to 32 GB VRAM; below 24 doctor refuses and names Wan 2.2."""
    total_gb, first = _read_gpu_vram_gb()
    need = f"LTX-2.5 needs {LTX25_MIN_VRAM_GB} to {LTX25_RECOMMENDED_VRAM_GB} GB VRAM"
    if first is None:
        return comfyclient.check(
            "ltx_vram",
            False,
            f"cannot read GPU VRAM; {need} (fallback: {WAN_FALLBACK})",
            f"use {WAN_FALLBACK} below {LTX25_MIN_VRAM_GB} GB VRAM or fix nvidia-smi",
        )
    if total_gb is None:
        return comfyclient.check(
            "ltx_vram",
            False,
            f"unreadable GPU VRAM {first!r}; {need} (fallback: {WAN_FALLBACK})",
            f"use {WAN_FALLBACK} below {LTX25_MIN_VRAM_GB} GB VRAM or check nvidia-smi",
        )
    if total_gb < LTX25_MIN_VRAM_GB:
        return comfyclient.check(
            "ltx_vram",
            False,
            f"{total_gb:.1f} GB VRAM is below the LTX-2.5 minimum ({LTX25_MIN_VRAM_GB} GB); "
            f"fall back to {WAN_FALLBACK}",
            f"{need} (no silent OOM); use {WAN_FALLBACK} instead",
        )
    if total_gb < LTX25_RECOMMENDED_VRAM_GB:
        return comfyclient.check(
            "ltx_vram",
            True,
            f"{total_gb:.1f} GB VRAM meets the LTX-2.5 minimum ({LTX25_MIN_VRAM_GB} GB); "
            f"{LTX25_RECOMMENDED_VRAM_GB} GB is comfortable",
        )
    return comfyclient.check(
        "ltx_vram",
        True,
        f"{total_gb:.1f} GB VRAM is comfortable for LTX-2.5 ({LTX25_RECOMMENDED_VRAM_GB} GB)",
    )


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    manifest = comfyclient.manifest(PACKAGE_DIR)
    checks = [
        comfyclient.doctor_gpu(),
        comfyclient.doctor_gpu_free(),
        _doctor_restore_vram(),
        _doctor_ltx_vram(),
        comfyclient.doctor_models(req, manifest, PULL_FIX),
        comfyclient.doctor_licenses(manifest, capped_fix=LTX25_CAPPED_FIX),
        comfyclient.doctor_checkout(manifest, PULL_FIX),
    ]
    if req.depth == "full":
        checks.append(comfyclient.doctor_server())
    return {"checks": checks}


runner.main()
