"""RelayVSR X2 single-step video super-resolution through ComfyUI.

``upscale.video`` upscales a source MP4 clip 2x in one diffusion step
(``steps=1``, ``cfg=1``) with the pinned RelayVSR X2 INT8 weights. The
ComfyUI client lives in the registry's shared ``facet_lib.comfyclient``
module and is imported lazily, so this module loads on machines without
it. Anything asking for more than one step, or any guidance above one,
fails with ``ValueError``: falling back to multi-step diffusion silently
would miss the point of the capability.
"""

from __future__ import annotations

import importlib
import json
import re
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any

PACKAGE_DIR = Path(__file__).resolve().parent
FLOW_NAME = "relayvsr-x2"
VIDEO_CAPABILITY = "upscale.video"
PULL_FIX = "facet pull upscale"
VIDEO_FPS_TOLERANCE = 0.01
SCALE = 2
SUMMARY_MAX = 160

#: Where facet links each RelayVSR weight inside the ComfyUI checkout.
MODEL_DIRS = {
    "relayvsr-x2-unet": "models/diffusion_models",
    "relayvsr-x2-vae": "models/vae",
}

#: The asset license record: RelayVSR is Apache-2.0, commercial use allowed.
LICENSE = {"model": "relayvsr-x2-unet", "spdx": "Apache-2.0", "commercial_use": True}

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
BAD_NAME_RE = re.compile(r"[^a-z0-9-]+")


def _client() -> Any:
    """The shared ComfyUI client, imported lazily per call."""
    return importlib.import_module("facet_lib.comfyclient")


def _is_one(value: Any, *, allow_float: bool) -> bool:
    """True only when ``value`` is strictly 1 (never a bool or rounded float)."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value == 1
    if isinstance(value, float):
        return allow_float and value == 1.0
    if isinstance(value, str):
        stripped = value.strip()
        try:
            return int(stripped) == 1 if not allow_float else float(stripped) == 1.0
        except ValueError:
            return False
    return False


def _require_single_step(inputs: dict[str, Any], graph: dict[str, Any]) -> None:
    """Reject anything but one step and unit guidance, in inputs and graph.

    Multi-step diffusion is never a fallback here: the capability is
    single-step by definition, so a request or a flow asking for more
    fails loudly instead of running something slower.
    """
    checks = (("steps", False), ("cfg", True))
    for key, allow_float in checks:
        if key in inputs and not _is_one(inputs[key], allow_float=allow_float):
            raise ValueError(f"upscale.video: {key} must be 1 for single-step RelayVSR X2")
    for body in graph.values():
        if not isinstance(body, dict) or body.get("class_type") != "KSampler":
            continue
        sampler_inputs = body.get("inputs")
        if not isinstance(sampler_inputs, dict):
            continue
        for key, allow_float in checks:
            raw = sampler_inputs.get(key)
            if isinstance(raw, str) and raw.startswith("$"):
                continue
            if raw is not None and not _is_one(raw, allow_float=allow_float):
                raise ValueError(f"upscale.video: the flow runs {key}={raw}, not single-step")
        denoise = sampler_inputs.get("denoise")
        if denoise is not None and not _is_one(denoise, allow_float=True):
            raise ValueError(f"upscale.video: the flow runs denoise={denoise}, not 1")


def _validate_inputs(inputs: dict[str, Any]) -> tuple[str, int, float]:
    name = str(inputs.get("name", ""))
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"upscale.video: invalid name {name!r}")
    seed = int(inputs.get("seed", 0))
    detail = float(inputs.get("detail", 1.0))
    if not 0 <= detail <= 1:
        raise ValueError(f"upscale.video: detail {detail} is outside 0..1")
    return name, seed, detail


def _resolve_source(inputs: dict[str, Any], req: Any) -> Path:
    raw = str(inputs.get("video", "")).strip()
    if not raw:
        raise ValueError("upscale.video: 'video' input is required")
    candidate = Path(raw)
    if not candidate.is_absolute():
        base = Path(str(req.piece_dir)) if str(req.piece_dir) else Path(".")
        candidate = base / candidate
    if not candidate.is_file():
        raise FileNotFoundError(f"{candidate}: source video not found")
    return candidate


def _license_info(manifest: dict[str, Any]) -> dict[str, Any]:
    """License record covering all RelayVSR models; non-Apache/capped wins."""
    by_id = {
        str(model["id"]): model
        for model in manifest.get("models", [])
        if isinstance(model, dict) and "id" in model
    }
    records: dict[str, dict[str, Any]] = {}
    for model_id in sorted(MODEL_DIRS):
        model = by_id.get(model_id)
        if model is None:
            raise ValueError(f"{model_id}: not pinned in the manifest")
        records[model_id] = {
            "model": str(model["id"]),
            "spdx": str(model["spdx"]),
            "commercial_use": bool(model["commercial_use"]),
        }
    for model_id in sorted(records):
        rec = records[model_id]
        if rec["spdx"] != "Apache-2.0" or rec["commercial_use"] is not True:
            return rec
    return records[LICENSE["model"]]


def _save(outputs: list[dict[str, Any]], name: str, out_dir: Path) -> list[Path]:
    client = _client()
    saved: list[Path] = []
    for index, output in enumerate(outputs):
        query = urllib.parse.urlencode(
            {key: output[key] for key in ("filename", "subfolder", "type")}
        )
        suffix = Path(str(output["filename"])).suffix or ".mp4"
        stem = f"{name}{suffix}" if len(outputs) == 1 else f"{name}-{index + 1}{suffix}"
        target = out_dir / stem
        target.write_bytes(client.get_bytes(f"/view?{query}"))
        saved.append(target)
    return saved


def run_video(req: Any) -> dict[str, Any]:
    """Upscale the piece's clip 2x in one RelayVSR step; return the MP4 asset."""
    client = _client()
    inputs = dict(req.inputs)
    name, seed, detail = _validate_inputs(inputs)
    manifest = client.manifest(PACKAGE_DIR)
    flow = client.flow(PACKAGE_DIR / "flows", FLOW_NAME)
    _require_single_step(inputs, flow["graph"])
    source = _resolve_source(inputs, req)
    known = set(flow.get("params", {}))
    entry = {key: value for key, value in inputs.items() if key in known}
    entry["seed"] = seed
    entry["detail"] = detail
    values = client.values(flow, {**entry, "image": "", "name": name})
    graph = client.fill(flow["graph"], values)
    _require_single_step(values, graph)
    client.check_models(flow["graph"], values, client.model_files(manifest))
    license_info = _license_info(manifest)
    client.link_models(req, client.checkout(manifest, PULL_FIX), MODEL_DIRS)
    uploaded = client.upload(source)
    print(f"{source.name} uploaded as {uploaded}", flush=True)
    values["image"] = uploaded
    graph = client.fill(flow["graph"], values)
    found = client.images(client.history(client.submit(graph)))
    out_dir = Path(str(req.out_dir))
    out_dir.mkdir(parents=True, exist_ok=True)
    assets: list[dict[str, Any]] = []
    for path in _save(found, name, out_dir):
        print(f"{path.name} ok", flush=True)
        probe = client.probe_video(path)
        assets.append(
            {
                "file": path.name,
                "name": name,
                "kind": "video",
                "mime": "video/mp4",
                "properties": {
                    "width": probe["width"],
                    "height": probe["height"],
                    "frames": probe["frames"],
                    "fps": probe["fps"],
                    "bytes": path.stat().st_size,
                },
                "params": {
                    "video": str(inputs.get("video", "")),
                    "seed": int(values.get("seed", 0)),
                    "detail": float(values.get("detail", 1.0)),
                    "steps": 1,
                    "cfg": 1,
                    "backend": "relayvsr",
                },
                "seed": int(values.get("seed", 0)),
                "inputs": [str(inputs.get("video", ""))],
                "license": dict(license_info),
            }
        )
    return {"tool": client.tool(manifest), "assets": assets}


def verify_video(req: Any) -> dict[str, Any]:
    """Check each MP4 is 2x the source size with its frames, rate and body intact."""
    client = _client()
    inputs = dict(req.inputs)
    source = _resolve_source(inputs, req)
    try:
        expected = client.probe_video(source)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {
            "assets": [
                {
                    "file": path.name,
                    "passed": False,
                    "metrics": {"error": f"source unreadable: {exc}"},
                    "thresholds": {},
                    "verifier": "ffmpeg",
                }
                for path in req.assets
            ]
        }
    thresholds = {
        "width": expected["width"] * SCALE,
        "height": expected["height"] * SCALE,
        "fps": expected["fps"],
        "frames": expected["frames"],
    }
    return {
        "assets": [
            client.verify_video(path, thresholds, VIDEO_FPS_TOLERANCE) for path in req.assets
        ],
    }


def _preview_name(stem: str) -> str:
    cleaned = BAD_NAME_RE.sub("-", stem.lower()).strip("-")
    return cleaned or "video"


def preview_video(req: Any) -> dict[str, Any]:
    """Write each MP4's ``<asset>.preview.json`` matching the video schema."""
    client = _client()
    inputs = dict(req.inputs)
    raw_video = str(inputs.get("video", ""))
    seed = int(inputs.get("seed", 0))
    entries = []
    for path in req.assets:
        probe = client.probe_video(path)
        src_stem = Path(raw_video).stem if raw_video else path.stem
        name = _preview_name(path.stem)
        fps = int(round(float(probe["fps"])))
        data = {
            "preview": 1,
            "kind": "video",
            "summary": (
                f"{name} · {probe['width']}×{probe['height']} · "
                f"{probe['frames']} frames · {fps} fps · seed {seed}"
            )[:SUMMARY_MAX],
            "name": name,
            "prompt": f"upscale video 2x (relayvsr-x2) of {src_stem}",
            "seed": seed,
            "width": probe["width"],
            "height": probe["height"],
            "length": probe["frames"],
            "fps": fps,
        }
        preview_name = f"{path.name}.preview.json"
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def doctor_checks(req: Any) -> list[dict[str, Any]]:
    """Fail-closed RelayVSR checks: weights, license, checkout and single step."""
    client = _client()
    manifest = client.manifest(PACKAGE_DIR)
    checks: list[dict[str, Any]] = []
    for model_id in sorted(MODEL_DIRS):
        expected = next(
            (m for m in manifest.get("models", []) if m.get("id") == model_id),
            None,
        )
        want = int(expected["bytes"]) if expected else 0
        try:
            path = req.model_path(model_id)
        except KeyError:
            checks.append(
                client.check(model_id, False, f"{model_id}: not in the request", PULL_FIX)
            )
            continue
        if not path.is_file():
            checks.append(client.check(model_id, False, f"{path}: missing", PULL_FIX))
        elif want and path.stat().st_size != want:
            checks.append(
                client.check(
                    model_id,
                    False,
                    f"{path}: {path.stat().st_size} bytes, manifest says {want}",
                    PULL_FIX,
                )
            )
        else:
            checks.append(client.check(model_id, True, f"{model_id} {path.stat().st_size} B"))
    try:
        info = _license_info(manifest)
        ok = info["spdx"] == "Apache-2.0" and info["commercial_use"] is True
        checks.append(
            client.check(
                "relayvsr-license",
                ok,
                f"{info['model']} ({info['spdx']})" if ok else f"{info} is not Apache-2.0",
                PULL_FIX if not ok else "",
            )
        )
    except ValueError as exc:
        checks.append(client.check("relayvsr-license", False, str(exc), PULL_FIX))
    checks.append(client.doctor_checkout(manifest, PULL_FIX))
    try:
        _require_single_step(
            {"steps": 1, "cfg": 1}, client.flow(PACKAGE_DIR / "flows", FLOW_NAME)["graph"]
        )
        checks.append(client.check("single-step", True, "relayvsr-x2 runs steps=1 cfg=1"))
    except ValueError as exc:
        checks.append(client.check("single-step", False, str(exc), "restore steps=1 cfg=1"))
    return checks
