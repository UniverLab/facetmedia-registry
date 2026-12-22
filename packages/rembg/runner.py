"""The rembg package runner: photo background removal on CPU.

Written on the runner SDK (``facet_runner_sdk``, copied into every
environment). Four verbs: ``run`` cuts the background out of the piece's
``photo`` with rembg on ``CPUExecutionProvider`` and writes the alpha PNG
plus a checkerboard ``-checkerboard`` PNG for edge review, ``verify``
re-opens both PNGs with Pillow, ``preview`` writes the image preview
file of each, ``doctor`` checks the imports and the weights' sha256.

The cutout takes an optional ``edge-mode``: ``plain`` runs U2NetP alone,
``decontaminate`` and ``matting`` add rembg's own edge options to that same
session, ``birefnet`` swaps the session for the bigger birefnet-general
model, ``birefnet-hr`` runs the BiRefNet-HR ONNX path at native 2048×2048
for fine-edge matting (with an MIT license record), and ``ben3`` runs the
BEN3 ONNX fast path with graded alpha instead of rembg. Modes are
alternatives, not layers: rembg's alpha matting already
decontaminates. ``rembg.video`` cuts each frame out through BEN3 and packs
the alpha frames into a transparent ``.webm`` (libvpx-vp9, yuva420p).

Heavy imports go through ``importlib`` inside the functions, so the pure
PNG side (verify, preview, doctor) still answers when rembg or
onnxruntime is broken; the weights arrive through ``facet pull`` and are
found through ``U2NET_HOME``, the directory rembg itself downloads into.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib
import importlib.metadata
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from facet_runner_sdk import Request, Runner
from PIL import Image, ImageDraw, ImageFilter

runner = Runner()

#: The manifest model id and the session rembg builds for it.
MODEL_ID = "u2netp"
MODEL_NAME = "u2netp"
#: The bigger session the ``birefnet`` edge mode uses instead.
BIREFNET_ID = "birefnet-general"
BIREFNET_NAME = "birefnet-general"
#: The BiRefNet-HR ONNX path: native 2048x2048 matting with fine-edge preservation.
BIREFNET_HR_ID = "birefnet-hr"
BIREFNET_HR_SIZE = 2048
BIREFNET_HR_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
BIREFNET_HR_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
#: The BEN3 ONNX fast path: background removal with alpha for image and video.
BEN3_ID = "ben3"
BEN3_NAME = "ben3"
#: BEN3 takes a square RGB input at this side length.
BEN3_SIZE = 1024
#: A graded alpha carries soft edges, never a flat mask: the minimum share
#: of semi-transparent (0 < a < 255) pixels the fidelity check demands.
_SEMI_SHARE = 0.005
#: The cutout's edge modes, cheapest first; ``plain`` is the default.
DEFAULT_EDGE_MODE = "plain"
EDGE_MODES = (DEFAULT_EDGE_MODE, "decontaminate", "matting", "birefnet", BEN3_ID, BIREFNET_HR_ID)
#: CPU only: the manifest declares gpu = false and the lab measured this.
PROVIDERS = ["CPUExecutionProvider"]
#: The checkerboard tile of the ``-checkerboard`` review image, as in the lab.
CHECKER_TILE = 32
CHECKER_FILL = "#d8dde2"
PULL_FIX = "facet pull rembg"
#: The cutout is deterministic given the weights; the seed labels the record.
SEED = 0
#: Clean paper: the mask threshold, the filter sizes and the paper sampling.
PAPER_THRESHOLD = 40
MAXFILTER = 15
BLUR = 6
BORDER_ROWS = 30
BORDER_INSET = 300
GRAIN_SIGMA = 1.6
GRAIN_SEED = 7
#: What the doctor proves importable, with the distribution each comes from.
DOCTOR_IMPORTS = (
    ("rembg", "rembg"),
    ("onnxruntime", "onnxruntime"),
    ("PIL", "pillow"),
)
_BAD_NAME = re.compile(r"[^a-z0-9-]+")


def _manifest() -> dict[str, Any]:
    """The parsed package.toml, for the tool identity and the weights hash."""
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _tool() -> dict[str, str]:
    manifest = _manifest()
    return {"name": str(manifest["tool_name"]), "version": str(manifest["version"])}


def _capability(req: Request) -> str:
    """The bare capability name (cutout, paper or video) this request asked for."""
    return req.capability.rsplit(".", 1)[-1]


def _photo(params: dict[str, Any], req: Request) -> Path:
    """The piece's photo, resolved against the piece directory."""
    raw = params.get("photo")
    if not raw:
        raise ValueError("the piece has no photo")
    path = Path(str(raw))
    if not path.is_absolute():
        path = req.piece_dir / path
    if not path.is_file():
        raise ValueError(f"{path}: no such photo")
    return path


def _plate(params: dict[str, Any], req: Request) -> Path:
    """The piece's plate, resolved against the piece directory."""
    raw = params.get("plate")
    if not raw:
        raise ValueError("the piece has no plate")
    path = Path(str(raw))
    if not path.is_absolute():
        path = req.piece_dir / path
    if not path.is_file():
        raise ValueError(f"{path}: no such plate")
    return path


def _video(params: dict[str, Any], req: Request) -> Path:
    """The piece's video, resolved against the piece directory."""
    raw = params.get("video")
    if not raw:
        raise ValueError("the piece has no video")
    path = Path(str(raw))
    if not path.is_absolute():
        path = req.piece_dir / path
    if not path.is_file():
        raise ValueError(f"{path}: no such video")
    return path


def _weights(req: Request, model_id: str = MODEL_ID) -> Path:
    """The pulled weights; rembg finds them through ``U2NET_HOME``."""
    return req.model_path(model_id)


def _session(req: Request, mode: str = DEFAULT_EDGE_MODE) -> Any:
    """A CPU session for the mode: birefnet-general, or U2NetP for the rest."""
    rembg = importlib.import_module("rembg")
    model_id, model_name = (
        (BIREFNET_ID, BIREFNET_NAME) if mode == "birefnet" else (MODEL_ID, MODEL_NAME)
    )
    os.environ["U2NET_HOME"] = str(_weights(req, model_id).parent)
    return rembg.new_session(model_name, providers=list(PROVIDERS))


def _onnx_session(req: Request, model_id: str) -> Any:
    """An ONNX session on CPU for a pulled model; the rembg paths stay untouched."""
    onnxruntime = importlib.import_module("onnxruntime")
    return onnxruntime.InferenceSession(str(_weights(req, model_id)), providers=list(PROVIDERS))


def _edge_mode(params: dict[str, Any]) -> str:
    """The requested edge mode, defaulting to ``plain``; anything else fails."""
    mode = str(params.get("edge-mode") or DEFAULT_EDGE_MODE)
    if mode not in EDGE_MODES:
        raise ValueError(f"edge-mode {mode!r} is not one of {', '.join(EDGE_MODES)}")
    return mode


def _checkerboard(cutout: Image.Image) -> Image.Image:
    """The cutout over a white/checkerboard, for judging edges by eye."""
    checker = Image.new("RGB", cutout.size, "white")
    draw = ImageDraw.Draw(checker)
    for y in range(0, checker.height, CHECKER_TILE):
        for x in range(0, checker.width, CHECKER_TILE):
            if (x // CHECKER_TILE + y // CHECKER_TILE) % 2:
                draw.rectangle(
                    (x, y, x + CHECKER_TILE - 1, y + CHECKER_TILE - 1), fill=CHECKER_FILL
                )
    checker.paste(cutout, mask=cutout.getchannel("A"))
    return checker


def _asset_name(stem: str) -> str:
    """A stem folded into the record's ``[a-z0-9][a-z0-9-]*`` name shape."""
    name = _BAD_NAME.sub("-", stem.lower()).strip("-")
    return name or "cutout"


def _size(path: Path) -> tuple[int, int]:
    with Image.open(path) as image:
        return int(image.width), int(image.height)


def _paper_color(rgb: np.ndarray) -> np.ndarray:
    """The border median: 30 rows top and bottom, 300 px in from each side.

    A plate smaller than the scan the numbers were tuned on keeps the same
    shape at its own scale (a tenth of the height, a quarter of the width),
    so the border is never empty and the paper never comes out black.
    """
    height, width = rgb.shape[:2]
    rows = max(1, min(BORDER_ROWS, height // 10))
    inset = min(BORDER_INSET, width // 4)
    border = np.concatenate(
        [
            rgb[:rows, inset : width - inset].reshape(-1, 3),
            rgb[height - rows :, inset : width - inset].reshape(-1, 3),
        ]
    )
    return np.median(border, axis=0)


def _paper_mask(mask: Image.Image) -> Image.Image:
    """The plate silhouette: threshold 40, MaxFilter 15, GaussianBlur 6."""
    return (
        mask.convert("L")
        .point(lambda value: 255 if value > PAPER_THRESHOLD else 0)
        .filter(ImageFilter.MaxFilter(MAXFILTER))
        .filter(ImageFilter.GaussianBlur(BLUR))
    )


def _clean_paper(image: Image.Image, mask: Image.Image) -> Image.Image:
    """Object pixels kept, everything else blended into even paper with grain."""
    alpha = np.asarray(mask, dtype=float)[..., None] / 255
    rgb = np.asarray(image, dtype=float)
    paper = _paper_color(rgb)
    rng = np.random.default_rng(GRAIN_SEED)
    grain = rng.normal(0, GRAIN_SIGMA, rgb.shape[:2])[..., None]
    clean = np.clip(paper + grain, 0, 255)
    return Image.fromarray((rgb * alpha + clean * (1 - alpha)).astype(np.uint8))


def _asset(
    photo: Path,
    path: Path,
    params: dict[str, Any],
    mode: str,
    checkerboard: bool = False,
) -> dict[str, Any]:
    """One output record: both PNGs share the photo's stem as their name."""
    width, height = _size(path)
    properties: dict[str, Any] = {"width": width, "height": height}
    if checkerboard:
        properties["checkerboard"] = True
    record: dict[str, Any] = {
        "file": path.name,
        "name": _asset_name(photo.stem),
        "kind": "image",
        "mime": "image/png",
        "properties": properties,
        "params": {"photo": str(params["photo"]), "edge-mode": mode},
        "seed": SEED,
        "inputs": [str(params["photo"])],
    }
    if mode == BIREFNET_HR_ID:
        record["license"] = {
            "spdx": "MIT",
            "model": BIREFNET_HR_ID,
            "terms_url": str(_manifest_model(BIREFNET_HR_ID)["terms_url"]),
        }
    return record


def _paper_asset(plate: Path, path: Path, params: dict[str, Any]) -> dict[str, Any]:
    """The clean-paper output record, named after the plate's stem."""
    width, height = _size(path)
    return {
        "file": path.name,
        "name": _asset_name(plate.stem),
        "kind": "image",
        "mime": "image/png",
        "properties": {"width": width, "height": height},
        "params": {"plate": str(params["plate"])},
        "seed": SEED,
        "inputs": [str(params["plate"])],
    }


def _refine(rembg: Any, image: Image.Image, session: Any, mode: str) -> Image.Image:
    """rembg's own option for the mode; birefnet already picked its session."""
    if mode == "decontaminate":
        return rembg.remove(image, session=session, decontaminate=True)
    if mode == "matting":
        return rembg.remove(image, session=session, alpha_matting=True)
    return rembg.remove(image, session=session)


def _ben3_cutout(image: Image.Image, session: Any) -> Image.Image:
    """The BEN3 cutout: square RGB in, the mask back out as the alpha channel."""
    rgb = image.convert("RGB")
    width, height = rgb.size
    small = rgb.resize((BEN3_SIZE, BEN3_SIZE))
    array = np.asarray(small, dtype=np.float32) / 255
    batch = np.transpose(array, (2, 0, 1))[None, ...]
    name = session.get_inputs()[0].name
    (mask,) = session.run(None, {name: batch})
    gray = Image.fromarray(
        (np.clip(np.asarray(mask, dtype=np.float32).squeeze(), 0, 1) * 255).astype(np.uint8),
        "L",
    )
    cutout = rgb.copy()
    cutout.putalpha(gray.resize((width, height)))
    return cutout


def _require_birefnet_hr_size(size: tuple[int, int]) -> None:
    """Refuse non-native inputs rather than silently downscaling or upscaling."""
    if size != (BIREFNET_HR_SIZE, BIREFNET_HR_SIZE):
        raise ValueError(
            f"{BIREFNET_HR_ID} requires a {BIREFNET_HR_SIZE}x{BIREFNET_HR_SIZE} input, "
            f"got {size[0]}x{size[1]}; no silent resize"
        )


def _birefnet_hr_cutout(image: Image.Image, session: Any) -> Image.Image:
    """The BiRefNet-HR cutout at native 2048x2048 resolution (no resize)."""
    _require_birefnet_hr_size(image.size)
    rgb = image.convert("RGB")
    scaled = np.asarray(rgb, dtype=np.float32) / np.float32(255.0)
    normalized = ((scaled - BIREFNET_HR_MEAN) / BIREFNET_HR_STD).astype(np.float32)
    batch = np.transpose(normalized, (2, 0, 1))[None, ...]
    name = session.get_inputs()[0].name
    (mask,) = session.run(None, {name: batch})
    squeezed = np.clip(np.asarray(mask, dtype=np.float32).squeeze(), 0, 1)
    if squeezed.shape != (BIREFNET_HR_SIZE, BIREFNET_HR_SIZE):
        raise ValueError(
            f"{BIREFNET_HR_ID} returned mask shape {squeezed.shape}, "
            f"expected ({BIREFNET_HR_SIZE}, {BIREFNET_HR_SIZE})"
        )
    gray = Image.fromarray(np.rint(squeezed * np.float32(255.0)).astype(np.uint8), "L")
    cutout = rgb.copy()
    cutout.putalpha(gray)
    return cutout


def _require_ffmpeg() -> str:
    """The host ffmpeg binary, or the package-manager fix when it is missing."""
    binary = shutil.which("ffmpeg")
    if binary is None:
        raise RuntimeError("ffmpeg is not on PATH; install it with your package manager")
    return binary


def _run_ffmpeg(args: list[str]) -> None:
    """Run ffmpeg non-interactively; a failure names the stderr tail."""
    binary = _require_ffmpeg()
    done = subprocess.run(
        [binary, "-nostdin", "-hide_banner", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        tail = done.stderr.strip().splitlines()
        detail = tail[-1] if tail else f"ffmpeg exited {done.returncode}"
        raise RuntimeError(f"ffmpeg exited {done.returncode}: {detail}")


def _extract_frames(video: Path, frames_dir: Path) -> list[Path]:
    """Every source frame as a PNG; the cutout runs per frame, not per stream."""
    _run_ffmpeg(["-y", "-i", str(video), str(frames_dir / "frame_%04d.png")])
    frames = sorted(frames_dir.glob("frame_*.png"))
    if not frames:
        raise ValueError(f"{video}: no frames extracted")
    return frames


def _encode_webm(frames_dir: Path, out: Path) -> None:
    """The cut frames back into one transparent .webm with the alpha kept."""
    _run_ffmpeg(
        [
            "-y",
            "-framerate",
            "30",
            "-i",
            str(frames_dir / "frame_%04d.png"),
            "-c:v",
            "libvpx-vp9",
            "-pix_fmt",
            "yuva420p",
            str(out),
        ]
    )


def _video_asset(video: Path, path: Path, params: dict[str, Any], frames: int) -> dict[str, Any]:
    """One transparent .webm record, named after the source video's stem."""
    return {
        "file": path.name,
        "name": _asset_name(video.stem),
        "kind": "video",
        "mime": "video/webm",
        "properties": {"frames": frames},
        "params": {"video": str(params["video"])},
        "seed": SEED,
        "inputs": [str(params["video"])],
    }


def _run_video(req: Request) -> dict[str, Any]:
    """Each frame through BEN3, then the alpha frames into a transparent .webm."""
    params = dict(req.inputs)
    video = _video(params, req)
    frames_dir = req.out_dir / f"{video.stem}-frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    for stale in frames_dir.glob("frame_*.png"):
        stale.unlink()
    session = _onnx_session(req, BEN3_ID)
    frames = _extract_frames(video, frames_dir)
    for frame in frames:
        with Image.open(frame) as shot:
            _ben3_cutout(shot.convert("RGB"), session).save(frame)
    out = req.out_dir / f"{video.stem}.webm"
    _encode_webm(frames_dir, out)
    for cut in frames_dir.glob("frame_*.png"):
        cut.unlink()
    with contextlib.suppress(OSError):
        frames_dir.rmdir()
    return {"tool": _tool(), "assets": [_video_asset(video, out, params, len(frames))]}


def _run_cutout(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    photo = _photo(params, req)
    mode = _edge_mode(params)
    if mode == BEN3_ID:
        cutout = _ben3_cutout(Image.open(photo).convert("RGB"), _onnx_session(req, BEN3_ID))
    elif mode == BIREFNET_HR_ID:
        with Image.open(photo) as source:
            _require_birefnet_hr_size(source.size)
            rgb = source.convert("RGB")
        cutout = _birefnet_hr_cutout(rgb, _onnx_session(req, BIREFNET_HR_ID))
    else:
        rembg = importlib.import_module("rembg")
        cutout = _refine(rembg, Image.open(photo).convert("RGBA"), _session(req, mode), mode)
    stem = photo.stem
    cutout_path = req.out_dir / f"{stem}.png"
    checkerboard_path = req.out_dir / f"{stem}-checkerboard.png"
    cutout.save(cutout_path)
    _checkerboard(cutout).save(checkerboard_path)
    assets = [
        _asset(photo, cutout_path, params, mode),
        _asset(photo, checkerboard_path, params, mode, checkerboard=True),
    ]
    return {"tool": _tool(), "assets": assets}


def _run_paper(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    plate = _plate(params, req)
    rembg = importlib.import_module("rembg")
    image = Image.open(plate).convert("RGB")
    mask = rembg.remove(image, session=_session(req), only_mask=True)
    clean = _clean_paper(image, _paper_mask(mask))
    path = req.out_dir / f"{plate.stem}-paper.png"
    clean.save(path)
    return {"tool": _tool(), "assets": [_paper_asset(plate, path, params)]}


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    if _capability(req) == "paper":
        return _run_paper(req)
    if _capability(req) == "video":
        return _run_video(req)
    return _run_cutout(req)


def _expected_mode(req: Request, path: Path) -> str:
    """RGBA for the cutout, RGB for its ``-checkerboard`` sibling and for clean paper.

    The piece's ``photo`` names both files exactly; without it the ``-checkerboard``
    suffix is the fallback.
    """
    if _capability(req) == "paper":
        return "RGB"
    photo = dict(req.inputs).get("photo")
    if photo:
        stem = Path(str(photo)).stem
        if path.name == f"{stem}-checkerboard.png":
            return "RGB"
        if path.name == f"{stem}.png":
            return "RGBA"
    return "RGB" if path.name.endswith("-checkerboard.png") else "RGBA"


def _is_flat(extrema: Any) -> bool:
    """Every band holds one value: a uniform image, never a real cutout or paper."""
    bands = extrema if isinstance(extrema[0], tuple) else (extrema,)
    return all(low == high for low, high in bands)


def _verify_video(path: Path) -> dict[str, Any]:
    """The .webm exists, carries the video suffix, and is not empty."""
    size = path.stat().st_size if path.is_file() else 0
    passed = path.suffix == ".webm" and size > 0
    return {
        "file": path.name,
        "passed": passed,
        "metrics": {"suffix": path.suffix, "bytes": size},
        "thresholds": {"suffix": ".webm"},
        "verifier": "stat",
    }


def _alpha_fidelity(path: Path, min_semi: float) -> dict[str, Any]:
    """Graded alpha, not a flat mask: semi-transparent edges plus clear corners."""
    with Image.open(path) as image:
        width, height = image.size
        alpha = image.getchannel("A").copy()
        total = width * height
        histogram = alpha.histogram()
        semi = sum(histogram[1:255])
        share = semi / total if total else 0
        corners = [
            alpha.getpixel((0, 0)),
            alpha.getpixel((width - 1, 0)),
            alpha.getpixel((0, height - 1)),
            alpha.getpixel((width - 1, height - 1)),
        ]
    clear = all(value == 0 for value in corners)
    return {
        "passed": bool(share > min_semi and clear),
        "metrics": {"semi_share": share, "corners": corners},
        "thresholds": {"semi_share": f">{min_semi}", "corners": [0, 0, 0, 0]},
    }


def _birefnet_hr_fidelity(path: Path) -> dict[str, Any]:
    """Native 2048x2048 graded alpha, not a downscaled proxy or flat mask."""
    result = _alpha_fidelity(path, _SEMI_SHARE)
    native = _size(path) == (BIREFNET_HR_SIZE, BIREFNET_HR_SIZE)
    metrics = dict(result["metrics"])
    metrics["native_resolution"] = native
    thresholds = dict(result["thresholds"])
    thresholds["native_resolution"] = True
    return {
        "passed": bool(result["passed"] and native),
        "metrics": metrics,
        "thresholds": thresholds,
    }


def _verify_asset(req: Request, path: Path) -> dict[str, Any]:
    """The PNG opens, is a PNG, and carries the mode its role demands."""
    if _capability(req) == "video":
        return _verify_video(path)
    expected = _expected_mode(req, path)
    thresholds: dict[str, Any] = {"mode": expected}
    try:
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            mode = image.mode
            width, height = image.size
    except (OSError, ValueError) as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": thresholds,
            "verifier": "pillow",
        }
    with Image.open(path) as image:
        flat = _is_flat(image.getextrema())
    thresholds["flat"] = False
    passed = path.suffix == ".png" and mode == expected and not flat
    metrics: dict[str, Any] = {"mode": mode, "width": width, "height": height, "flat": flat}
    edge = str(dict(req.inputs).get("edge-mode") or DEFAULT_EDGE_MODE)
    if passed and expected == "RGBA":
        fidelity = None
        if edge == BEN3_ID:
            fidelity = _alpha_fidelity(path, _SEMI_SHARE)
        elif edge == BIREFNET_HR_ID:
            fidelity = _birefnet_hr_fidelity(path)
        if fidelity is not None:
            passed = bool(fidelity["passed"])
            metrics.update(fidelity["metrics"])
            thresholds.update(fidelity["thresholds"])
    return {
        "file": path.name,
        "passed": passed,
        "metrics": metrics,
        "thresholds": thresholds,
        "verifier": "pillow",
    }


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    return {"assets": [_verify_asset(req, path) for path in req.assets]}


def _webm_size(path: Path) -> tuple[int, int]:
    """The .webm's frame size from ffprobe; the video preview schema needs it."""
    probe = shutil.which("ffprobe")
    if probe is None:
        raise RuntimeError("ffprobe is not on PATH; install it with your package manager")
    done = subprocess.run(
        [
            probe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise RuntimeError(f"ffprobe exited {done.returncode}: {done.stderr.strip()}")
    streams = json.loads(done.stdout).get("streams", [])
    if not streams:
        raise ValueError(f"{path.name}: no video stream to preview")
    return int(streams[0]["width"]), int(streams[0]["height"])


def _preview_data(path: Path, name: str, prompt: str) -> dict[str, Any]:
    """The preview schema's fields, measured from the PNG or the .webm itself."""
    if path.suffix == ".webm":
        width, height = _webm_size(path)
        return {
            "preview": 1,
            "kind": "video",
            "summary": f"{name} · {width}×{height}"[:160],
            "name": name,
            "prompt": prompt,
            "seed": SEED,
            "width": width,
            "height": height,
        }
    width, height = _size(path)
    return {
        "preview": 1,
        "kind": "image",
        "summary": f"{name} · {width}×{height}"[:160],
        "name": name,
        "prompt": prompt,
        "seed": SEED,
        "width": width,
        "height": height,
    }


def _preview_source(req: Request, params: dict[str, Any]) -> tuple[str, str]:
    """The input's stem and the prompt that labels the record."""
    if _capability(req) == "paper":
        plate = params.get("plate")
        stem = Path(str(plate)).stem if plate else ""
        return stem, f"clean paper of {stem}" if stem else "clean paper"
    if _capability(req) == "video":
        video = params.get("video")
        stem = Path(str(video)).stem if video else ""
        return stem, f"cutout of {stem}" if stem else "cutout"
    photo = params.get("photo")
    stem = Path(str(photo)).stem if photo else ""
    return stem, f"cutout of {stem}" if stem else "cutout"


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    stem, prompt = _preview_source(req, params)
    name = _asset_name(stem)
    entries = []
    for path in req.assets:
        data = _preview_data(path, name, prompt)
        preview_name = f"{path.name}.preview.json"
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
        entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """One doctor check; every failure names what fixes it."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _version(distribution: str) -> str:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _doctor_imports(depth: str = "quick") -> dict[str, Any]:
    """rembg, onnxruntime and Pillow, each with its version.

    The quick depth only finds each module and reads its installed version:
    importing onnxruntime and rembg cold overruns the 10 s quick budget. The
    full depth imports them, so a module present but broken still fails.
    """
    found: list[str] = []
    broken: list[str] = []
    for module_name, distribution in DOCTOR_IMPORTS:
        try:
            if depth != "full":
                if importlib.util.find_spec(module_name) is None:
                    raise ModuleNotFoundError(f"No module named {module_name!r}")
                found.append(f"{module_name} {_version(distribution)}")
                continue
            module = importlib.import_module(module_name)
            found.append(f"{module_name} {getattr(module, '__version__', _version(distribution))}")
        except Exception as exc:  # catch-all: one broken import must not hide the rest
            broken.append(f"{module_name}: {exc}")
    if broken:
        return _check("imports", False, "; ".join(broken), PULL_FIX)
    return _check("imports", True, ", ".join(found))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _manifest_model(model_id: str = MODEL_ID) -> dict[str, Any]:
    models = _manifest().get("models")
    for model in models if isinstance(models, list) else []:
        if str(model.get("id")) == model_id:
            return model
    raise ValueError(f"package.toml has no model {model_id!r}")


def _doctor_sha256_weights(req: Request, name: str, model_id: str) -> dict[str, Any]:
    """A pulled model file exists at the manifest's size and hashes to its sha256."""
    model = _manifest_model(model_id)
    want = str(model["sha256"])
    want_bytes = int(model["bytes"])
    try:
        path = _weights(req, model_id)
    except KeyError:
        return _check(name, False, f"{model_id}: not in this request", PULL_FIX)
    if not path.is_file():
        return _check(name, False, f"{model_id}: missing at {path}", PULL_FIX)
    size = path.stat().st_size
    if size != want_bytes:
        return _check(
            name,
            False,
            f"{model_id}: {size} bytes, manifest says {want_bytes}",
            PULL_FIX,
        )
    got = _sha256(path)
    if got != want:
        return _check(
            name,
            False,
            f"{model_id}: sha256 {got[:12]}…, manifest says {want[:12]}…",
            PULL_FIX,
        )
    return _check(name, True, f"{model_id} {size} B, sha256 verified")


def _doctor_birefnet(req: Request) -> dict[str, Any]:
    """birefnet-general is present at the manifest's size; rembg hashes it."""
    model = _manifest_model(BIREFNET_ID)
    want_bytes = int(model["bytes"])
    try:
        path = _weights(req, BIREFNET_ID)
    except KeyError:
        return _check("birefnet-weights", False, f"{BIREFNET_ID}: not in this request", PULL_FIX)
    if not path.is_file():
        return _check("birefnet-weights", False, f"{BIREFNET_ID}: missing at {path}", PULL_FIX)
    size = path.stat().st_size
    if size != want_bytes:
        return _check(
            "birefnet-weights",
            False,
            f"{BIREFNET_ID}: {size} bytes, manifest says {want_bytes}",
            PULL_FIX,
        )
    return _check("birefnet-weights", True, f"{BIREFNET_ID} {size} B, size verified")


def _doctor_ffmpeg() -> dict[str, Any]:
    """The host ffmpeg binary the video path shells out to for frames and webm."""
    binary = shutil.which("ffmpeg")
    if binary is None:
        return _check(
            "ffmpeg",
            False,
            "ffmpeg: not on PATH",
            "install ffmpeg with your package manager",
        )
    return _check("ffmpeg", True, f"ffmpeg at {binary}")


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [_doctor_imports(req.depth), _doctor_sha256_weights(req, "weights", MODEL_ID)]
    if _capability(req) == "video":
        checks.append(_doctor_ffmpeg())
        checks.append(_doctor_sha256_weights(req, "ben3-weights", BEN3_ID))
    else:
        mode = _edge_mode(dict(req.inputs))
        if mode == "birefnet":
            checks.append(_doctor_birefnet(req))
        elif mode == BIREFNET_HR_ID:
            checks.append(_doctor_sha256_weights(req, "birefnet-hr-weights", BIREFNET_HR_ID))
        elif mode == BEN3_ID:
            checks.append(_doctor_sha256_weights(req, "ben3-weights", BEN3_ID))
    return {"checks": checks}


runner.main()
