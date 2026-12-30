"""The upscale package runner: SeedVR2 enhance via ComfyUI, Spandrel, RelayVSR video.

Five verbs on ``facet_runner_sdk``:
- ``run``: upscales the input image with the ``seedvr2`` diffusion flow
  through ComfyUI (exact target size, long side capped at 3072, reflection
  pad to a multiple of 64, crop back), or with SPAN, RealPLKSR and HAT
  through Spandrel when torch is installed (4x + Pillow LANCZOS downscale
  for 2x), and returns one ``image`` asset with measured dimensions and
  bytes plus the scale record.
- ``verify``: re-opens outputs with Pillow and checks exact target
  dimensions, valid format, and non-blank pixel extrema.
- ``preview``: emits ``<asset>.preview.json`` matching ``schemas/preview/image.schema.json``.
- ``doctor``: ``quick`` checks the GPU, the seedvr2 and RelayVSR models,
  their licences, the ComfyUI checkout and Pillow; ``full`` also probes
  the ComfyUI server facet starts.

Two enhance paths. The ``seedvr2`` model runs the ``seedvr2-image`` flow
(``seedvr2_backend``) on the GPU through ComfyUI. The SPAN, RealPLKSR and
HAT models (``spandrel_backend``) need torch and spandrel; when those are
missing, ``run`` fails with the reason and never substitutes another
model. On an AMD card only ``seedvr2`` is available: the Spandrel models
are rejected before the server starts. ``upscale.video``
(``relayvsr_backend``) runs single-step 2x RelayVSR X2 INT8 video
super-resolution through ComfyUI. Each asset's ``params.backend`` records
``seedvr2``, ``spandrel``, or ``relayvsr``.
"""

from __future__ import annotations

import importlib
import json
import os
import re
import sys
import tempfile
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

import PIL  # noqa: E402
import relayvsr_backend  # noqa: E402
import seedvr2_backend  # noqa: E402
from facet_runner_sdk import Request, Runner  # noqa: E402
from PIL import Image  # noqa: E402
from spandrel_backend import BACKEND_MODELS, BACKEND_NAME  # noqa: E402
from spandrel_backend import upscale as spandrel_upscale  # noqa: E402

runner = Runner()

VERIFIER = "upscale"
SEED = 0
PULL_FIX = "facet pull upscale"

BAD_NAME_RE = re.compile(r"[^a-z0-9-]+")


def _manifest() -> dict[str, Any]:
    path = Path(__file__).resolve().parent / "package.toml"
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _tool() -> dict[str, str]:
    manifest = _manifest()
    return {"name": str(manifest["tool_name"]), "version": str(manifest["version"])}


def _comfyclient() -> Any:
    """The shared ComfyUI client, imported lazily per call."""
    return importlib.import_module("facet_lib.comfyclient")


def _save_resized(tmp_4x: Path, out_path: Path, target_size: tuple[int, int], fmt: str) -> None:
    pil_fmt = seedvr2_backend.FORMATS[fmt][0]
    with Image.open(tmp_4x) as img:
        resized = img.resize(target_size, Image.Resampling.LANCZOS)
        if fmt == "jpg" and resized.mode != "RGB":
            resized = resized.convert("RGB")
        resized.save(out_path, format=pil_fmt)


class _Job(NamedTuple):
    src: Path
    out_path: Path
    scale: str
    model: str
    fmt: str
    src_size: tuple[int, int]


def _run_spandrel(req: Request, job: _Job) -> None:
    try:
        weights = req.model_path(job.model)
    except KeyError as exc:
        raise RuntimeError(f"{job.model}: weights not in request; run facet pull upscale") from exc
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_4x = Path(tmp_dir) / "upscale_4x.png"
        spandrel_upscale(weights, job.model, job.src, tmp_4x)
        # Spandrel keeps its historic uncapped behaviour: exact src * scale.
        # Only the seedvr2 path applies the 3072 long-side cap.
        factor = int(job.scale)
        _save_resized(
            tmp_4x, job.out_path, (job.src_size[0] * factor, job.src_size[1] * factor), job.fmt
        )


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    if req.capability == relayvsr_backend.VIDEO_CAPABILITY:
        return relayvsr_backend.run_video(req)
    params = dict(req.inputs)
    name, scale, model, fmt = seedvr2_backend.validate_inputs(params)
    seedvr2_backend.reject_unsupported_on_amd(model)
    src = seedvr2_backend.resolve_source(params, req)
    with Image.open(src) as img:
        src_size = img.size

    out_dir = Path(os.path.abspath(req.out_dir))
    out_dir.mkdir(parents=True, exist_ok=True)
    job = _Job(src, out_dir / f"{name}.{fmt}", scale, model, fmt, src_size)
    record: dict[str, Any] = {
        "image": str(params.get("image", "")),
        "scale": scale,
        "model": model,
        "format": fmt,
    }
    if model in BACKEND_MODELS:
        backend = BACKEND_NAME
        _run_spandrel(req, job)
        with Image.open(job.out_path) as out_img:
            width, height = out_img.size
        factor = int(scale)
        record.update(
            {
                "scale_requested": factor,
                "scale_applied": factor,
                "scale_capped": False,
            }
        )
    else:
        backend = "seedvr2"
        outcome = seedvr2_backend.run_enhance(req, job)
        width, height = outcome["width"], outcome["height"]
        record.update(
            {
                "scale_requested": outcome["scale_requested"],
                "scale_applied": outcome["scale_applied"],
                "scale_capped": outcome["scale_capped"],
            }
        )
    record["backend"] = backend

    return {
        "tool": _tool(),
        "assets": [
            {
                "file": job.out_path.name,
                "name": name,
                "kind": "image",
                "mime": seedvr2_backend.FORMATS[fmt][1],
                "properties": {
                    "width": width,
                    "height": height,
                    "bytes": job.out_path.stat().st_size,
                },
                "params": record,
                "seed": SEED,
                "inputs": [str(params.get("image", ""))],
            }
        ],
    }


def _non_blank(img: Image.Image) -> bool:
    extrema = img.convert("RGB").getextrema()
    return any(lo != hi for lo, hi in extrema)


def _want_size(params: Mapping[str, Any], src_size: tuple[int, int]) -> tuple[int, int]:
    scale = str(params.get("scale", "4"))
    model = str(params.get("model", "seedvr2"))
    if model in BACKEND_MODELS:
        factor = int(scale)
        return (src_size[0] * factor, src_size[1] * factor)
    target = seedvr2_backend.target_size(src_size[0], src_size[1], scale)
    return (target.width, target.height)


def _verify_one(path: Path, want: tuple[int, int], expected_fmt: str) -> dict[str, Any]:
    want_w, want_h = want
    want_pil_fmt = seedvr2_backend.FORMATS[expected_fmt][0]
    thresholds = {"width": want_w, "height": want_h, "format": want_pil_fmt}
    try:
        with Image.open(path) as img:
            img.verify()
        with Image.open(path) as img:
            width, height = img.size
            pil_fmt = (img.format or "").upper()
            non_blank = _non_blank(img)
    except (OSError, ValueError) as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": thresholds,
            "verifier": VERIFIER,
        }

    suffix_ok = path.suffix.lower() == f".{expected_fmt}"
    passed = (
        suffix_ok and pil_fmt == want_pil_fmt and width == want_w and height == want_h and non_blank
    )
    return {
        "file": path.name,
        "passed": passed,
        "metrics": {
            "width": width,
            "height": height,
            "format": pil_fmt,
            "non_blank": non_blank,
        },
        "thresholds": thresholds,
        "verifier": VERIFIER,
    }


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    if req.capability == relayvsr_backend.VIDEO_CAPABILITY:
        return relayvsr_backend.verify_video(req)
    params = dict(req.inputs)
    expected_fmt = str(params.get("format", "png"))
    if expected_fmt not in seedvr2_backend.FORMATS:
        expected_fmt = "png"
    src = seedvr2_backend.resolve_source(params, req)
    with Image.open(src) as img:
        src_size = img.size
    want = _want_size(params, src_size)
    return {
        "assets": [_verify_one(path, want, expected_fmt) for path in req.assets],
    }


def _asset_name(stem: str) -> str:
    cleaned = BAD_NAME_RE.sub("-", stem.lower()).strip("-")
    return cleaned or "image"


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    if req.capability == relayvsr_backend.VIDEO_CAPABILITY:
        return relayvsr_backend.preview_video(req)
    params = dict(req.inputs)
    scale = str(params.get("scale", "4"))
    model = str(params.get("model", "seedvr2"))
    raw_img = str(params.get("image", ""))
    entries = []
    for path in req.assets:
        src_stem = Path(raw_img).stem if raw_img else path.stem
        with Image.open(path) as img:
            width, height = img.size
        name = _asset_name(path.stem)
        data = {
            "preview": 1,
            "kind": "image",
            "summary": f"{name} · {width}×{height}"[:160],
            "name": name,
            "prompt": f"upscale {scale}x ({model}) of {src_stem}",
            "seed": SEED,
            "width": width,
            "height": height,
        }
        preview_name = f"{path.name}.preview.json"
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _doctor_imports() -> dict[str, Any]:
    version = str(getattr(PIL, "__version__", "unknown"))
    return _check("imports", True, f"pillow {version}")


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    client = _comfyclient()
    manifest = _manifest()
    checks = [
        client.doctor_gpu(),
        client.doctor_gpu_free(),
        client.doctor_models(req, manifest, PULL_FIX),
        client.doctor_licenses(manifest),
        client.doctor_checkout(manifest, PULL_FIX),
        _doctor_imports(),
    ]
    try:
        checks.extend(relayvsr_backend.doctor_checks(req))
    except Exception as exc:
        checks.append(
            _check("relayvsr", False, f"RelayVSR checks unavailable: {exc}", "facet pull upscale")
        )
    if req.depth == "full":
        checks.append(client.doctor_server())
    return {"checks": checks}


if __name__ == "__main__":
    runner.main()
