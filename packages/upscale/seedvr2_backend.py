"""SeedVR2 image enhancement through ComfyUI for ``upscale.enhance``.

With model ``seedvr2`` (the default) the runner resizes the source still to
the exact target size with Pillow Lanczos, pads the right and bottom edges
by reflection up to the next multiple of 64, submits the
``seedvr2-image`` flow at that padded size, and crops the decoded image
back to the exact target. The long side of the target never exceeds 3072
pixels: when ``scale`` times the source would pass it, the factor is
reduced so the long side lands exactly on 3072.

The ComfyUI client lives in the registry's shared ``facet_lib.comfyclient``
module and is imported lazily, so this module loads on machines without it.
"""

from __future__ import annotations

import importlib
import os
import re
import sys
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any, NamedTuple

from PIL import Image
from spandrel_backend import BACKEND_MODELS

PACKAGE_DIR = Path(__file__).resolve().parent
FLOW_NAME = "seedvr2-image"
ENHANCE_CAPABILITY = "upscale.enhance"
PULL_FIX = "facet pull upscale"
SEED = 0

#: The long side of an enhance target never exceeds this many pixels.
MAX_LONG_SIDE = 3072
#: The padded size is a multiple of this; the flow resizes nothing further.
TILE_MULTIPLE = 64
#: Facet sets this in the runner's environment only when it found an AMD
#: card through WSL2; that variable is what AMD detection reads.
AMD_MARKER_ENV = "HSA_ENABLE_DXG_DETECTION"
#: Rejection when a Spandrel model is asked for on an AMD card.
AMD_ONLY_SEEDVR2 = "on AMD only seedvr2 is available: spandrel models need CUDA"

#: Where facet links each SeedVR2 weight inside the ComfyUI checkout.
MODEL_DIRS = {
    "upscale-seedvr2-unet": "models/diffusion_models",
    "upscale-seedvr2-vae": "models/vae",
}

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
SCALES = ("2", "4")
FORMATS: dict[str, tuple[str, str]] = {
    "png": ("PNG", "image/png"),
    "jpg": ("JPEG", "image/jpeg"),
    "webp": ("WEBP", "image/webp"),
}


class TargetSize(NamedTuple):
    """The exact enhance dimensions and the factor that produced them."""

    width: int
    height: int
    requested: int
    applied: float
    capped: bool


def _client() -> Any:
    """The shared ComfyUI client, imported lazily per call."""
    return importlib.import_module("facet_lib.comfyclient")


def validate_inputs(params: dict[str, Any]) -> tuple[str, str, str, str]:
    """The enhance name, scale, model and format; the model defaults to seedvr2."""
    name = str(params.get("name", ""))
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"upscale.enhance: invalid name {name!r}")
    scale = str(params.get("scale", "4"))
    if scale not in SCALES:
        raise ValueError(f"upscale.enhance: invalid scale {scale!r}")
    model = str(params.get("model", "seedvr2"))
    if model != "seedvr2" and model not in BACKEND_MODELS:
        raise ValueError(f"upscale.enhance: invalid model {model!r}")
    fmt = str(params.get("format", "png"))
    if fmt not in FORMATS:
        raise ValueError(f"upscale.enhance: invalid format {fmt!r}")
    return name, scale, model, fmt


def resolve_source(params: dict[str, Any], req: Any) -> Path:
    """The source still, resolved relative to the piece file."""
    raw = str(params.get("image", "")).strip()
    if not raw:
        raise ValueError("upscale.enhance: 'image' input is required")
    candidate = Path(raw)
    if not candidate.is_absolute():
        base = Path(str(req.piece_dir)) if str(req.piece_dir) else Path(".")
        candidate = base / candidate
    if not candidate.is_file():
        raise FileNotFoundError(f"{candidate}: source image not found")
    return candidate


def is_amd() -> bool:
    """Whether this machine is an AMD card, by facet's marker."""
    return os.environ.get(AMD_MARKER_ENV) == "1"


def reject_unsupported_on_amd(model: str) -> None:
    """Refuse Spandrel models on AMD before the runner touches the server."""
    if model != "seedvr2" and is_amd():
        raise ValueError(f"upscale.enhance: {AMD_ONLY_SEEDVR2} (asked for {model})")


def target_size(src_w: int, src_h: int, scale: str) -> TargetSize:
    """The exact output size for this source and scale, capped at 3072.

    The uncapped target is the source times the scale; when its long side
    passes 3072 the factor shrinks so the long side is exactly 3072 and
    the other side keeps the source proportion to the nearest pixel.
    """
    requested = int(scale)
    uncapped_w = src_w * requested
    uncapped_h = src_h * requested
    if max(uncapped_w, uncapped_h) <= MAX_LONG_SIDE:
        return TargetSize(uncapped_w, uncapped_h, requested, float(requested), False)
    applied = MAX_LONG_SIDE / max(src_w, src_h)
    width = int(src_w * applied + 0.5)
    height = int(src_h * applied + 0.5)
    if max(width, height) != MAX_LONG_SIDE:
        width = min(width, MAX_LONG_SIDE)
        height = min(height, MAX_LONG_SIDE)
    return TargetSize(width, height, requested, applied, True)


def pad_reflect(img: Image.Image) -> tuple[Image.Image, int, int]:
    """Pad the right and bottom edges by reflection to a multiple of 64.

    Each axis grows in passes: every pass mirrors at most the current
    width (or height), so even a pad wider than the image stays a true
    reflection. Returns the padded image and the two pad widths.
    """
    pad_w = (-img.width) % TILE_MULTIPLE
    pad_h = (-img.height) % TILE_MULTIPLE
    out = img
    need = pad_w
    while need > 0:
        take = min(need, out.width)
        strip = out.crop((out.width - take, 0, out.width, out.height))
        strip = strip.transpose(Image.FLIP_LEFT_RIGHT)
        canvas = Image.new(out.mode, (out.width + take, out.height))
        canvas.paste(out, (0, 0))
        canvas.paste(strip, (out.width, 0))
        out = canvas
        need -= take
    need = pad_h
    while need > 0:
        take = min(need, out.height)
        strip = out.crop((0, out.height - take, out.width, out.height))
        strip = strip.transpose(Image.FLIP_TOP_BOTTOM)
        canvas = Image.new(out.mode, (out.width, out.height + take))
        canvas.paste(out, (0, 0))
        canvas.paste(strip, (0, out.height))
        out = canvas
        need -= take
    return out, pad_w, pad_h


def _save(outputs: list[dict[str, Any]], name: str, out_dir: Path) -> list[Path]:
    client = _client()
    saved: list[Path] = []
    for index, output in enumerate(outputs):
        query = urllib.parse.urlencode(
            {key: output[key] for key in ("filename", "subfolder", "type")}
        )
        suffix = Path(str(output["filename"])).suffix or ".png"
        stem = f"{name}{suffix}" if len(outputs) == 1 else f"{name}-{index + 1}{suffix}"
        target = out_dir / stem
        target.write_bytes(client.get_bytes(f"/view?{query}"))
        saved.append(target)
    return saved


def run_enhance(req: Any, job: Any) -> dict[str, Any]:
    """Run the seedvr2 flow for one enhance job; return its size record.

    Resizes the source to the exact target with Lanczos, pads to a
    multiple of 64, submits the flow at the padded size, crops the
    decoded image back to the exact target and writes it. Prints the
    cap line to stderr only when the 3072 limit reduced the factor.
    """
    client = _client()
    target = target_size(job.src_size[0], job.src_size[1], job.scale)
    if target.capped:
        print(
            f"scale reduced by the {MAX_LONG_SIDE} limit: "
            f"requested {target.requested}x, applied {target.applied:g}x",
            file=sys.stderr,
            flush=True,
        )
    manifest = client.manifest(PACKAGE_DIR)
    flow = client.flow(PACKAGE_DIR / "flows", FLOW_NAME)
    with Image.open(job.src) as src_img:
        resized = src_img.resize((target.width, target.height), Image.Resampling.LANCZOS)
        padded, _, _ = pad_reflect(resized.copy())
        padded_size = padded.size
    known = set(flow.get("params", {}))
    name = job.out_path.stem
    entry = {key: value for key, value in dict(req.inputs).items() if key in known}
    values = client.values(flow, {**entry, "image": "", "name": name})
    values["width"] = padded_size[0]
    values["height"] = padded_size[1]
    values["seed"] = SEED
    graph = client.fill(flow["graph"], values)
    client.check_models(flow["graph"], values, client.model_files(manifest))
    client.link_models(req, client.checkout(manifest, PULL_FIX), MODEL_DIRS)
    with _TemporaryUpload(padded) as upload_path:
        uploaded = client.upload(upload_path)
        print(f"{job.src.name} uploaded as {uploaded}", flush=True)
        values["image"] = uploaded
        graph = client.fill(flow["graph"], values)
        found = client.images(client.history(client.submit(graph)))
    out_dir = Path(str(req.out_dir))
    out_dir.mkdir(parents=True, exist_ok=True)
    pil_fmt, _mime = FORMATS[job.fmt]
    final_name = f"{name}.{job.fmt}"
    for path in _save(found, f"{name}-server", out_dir):
        with Image.open(path) as decoded:
            cropped = decoded.crop((0, 0, target.width, target.height))
            if job.fmt == "jpg" and cropped.mode != "RGB":
                cropped = cropped.convert("RGB")
            cropped.save(out_dir / final_name, format=pil_fmt)
        path.unlink()
    return {
        "width": target.width,
        "height": target.height,
        "scale_requested": target.requested,
        "scale_applied": target.applied if target.capped else target.requested,
        "scale_capped": target.capped,
    }


class _TemporaryUpload:
    """Hold the padded source as a PNG file for the duration of an upload."""

    def __init__(self, img: Image.Image) -> None:
        self._img = img
        self._path: Path | None = None

    def __enter__(self) -> Path:
        handle = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
        self._path = Path(handle.name)
        handle.close()
        self._img.save(self._path, format="PNG")
        return self._path

    def __exit__(self, *exc: Any) -> None:
        if self._path is not None:
            self._path.unlink(missing_ok=True)
