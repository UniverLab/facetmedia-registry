"""The bob package runner: experimental CPU path-traced renders with Bob 1.3.

Bob is experimental and Linux x86_64 only. The pinned bare executable is
downloaded once as the ``bob-linux-x86_64`` model; every verb copies it to a
private folder, checks ``--version`` and removes the folder when it ends. The
runner reads the engine's one JSON line, never its text, and refuses a run
when any part is not watertight or the script's units are not supported.

Verbs on the runner SDK: ``run`` writes ``<name>.png`` (one frame) and
``<name>.gif`` or ``<name>.y4m`` as ``cad`` assets; ``verify`` re-checks each
asset with the engine and its containers; ``preview`` shapes the still into
the ``cad`` preview document in millimetres; ``doctor`` checks the platform,
the model and, at full depth, one smoke render.
"""

from __future__ import annotations

import json
import platform
import re
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bob_verify  # noqa: E402
from bob_engine import (  # noqa: E402
    MODEL_ID,
    MODEL_SHA256,
    VERSION_LINE,
    evaluate,
    sha256_of,
    staged_engine,
)
from bob_measure import (  # noqa: E402
    measure,
    parse_size,
    png_size,
    require_watertight,
    script_factor,
)
from facet_runner_sdk import Request, Runner  # noqa: E402

runner = Runner()

#: The tool the capability runs, pinned by the manifest and the release.
TOOLS: dict[str, dict[str, str]] = {"bob.render": {"name": "bob", "version": "1.3"}}
#: What each run writes: extension -> mime. The still is required; so is the animation.
FILES: dict[str, str] = {"png": "image/png", "gif": "image/gif", "y4m": "video/yuv4mpeg"}
#: The record's properties, in the order a run writes them.
PROPERTIES = ("volume_mm3", "bbox_mm", "faces", "solids", "frames", "format", "size")
#: The animation defaults and limits from the manifest.
DEFAULT_FRAMES = 24
MAX_FRAMES = 240
DEFAULT_FPS = 24
MAX_FPS = 60
FORMATS = ("gif", "y4m")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
FIX = "facet pull bob"


@dataclass(frozen=True)
class Options:
    """The validated render inputs of one run."""

    frames: int
    fps: int
    fmt: str
    size: str | None


def _gate() -> None:
    """The platform gate: Linux x86_64 only, in every verb."""
    system, machine = platform.system(), platform.machine()
    if system == "Linux" and machine == "x86_64":
        return
    raise RuntimeError(f"bob: bob is Linux x86_64 only: refusing {system} {machine}")


def _model(req: Request) -> Path:
    """The downloaded bare executable the manifest pins."""
    return req.model_path(MODEL_ID)


def _int_input(params: Mapping[str, Any], key: str, default: int, low: int, high: int) -> int:
    """An integer input in its range, or a named refusal."""
    try:
        value = int(params.get(key, default))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"bob: {key} must be an integer (bob render): {exc}") from exc
    if not low <= value <= high:
        raise ValueError(f"bob: {key} must be {low}..{high}, got {value} (bob render)")
    return value


def _options(params: Mapping[str, Any]) -> Options:
    """The render options, validated before the engine starts."""
    fmt = str(params.get("format", "gif"))
    if fmt not in FORMATS:
        raise ValueError(f"bob: unknown format: {fmt} (bob render; want gif or y4m)")
    size = params.get("size")
    if size is not None:
        size = str(size)
        parse_size(size)
    return Options(
        frames=_int_input(params, "frames", DEFAULT_FRAMES, 1, MAX_FRAMES),
        fps=_int_input(params, "fps", DEFAULT_FPS, 1, MAX_FPS),
        fmt=fmt,
        size=size,
    )


def _script(params: Mapping[str, Any], piece_dir: Path) -> Path:
    """The ``.pipe`` script, resolved against the piece folder."""
    raw = params.get("script")
    if not isinstance(raw, str) or not raw:
        raise ValueError("bob: script must be a non-empty path string (bob render)")
    path = Path(raw)
    if not path.is_absolute():
        path = piece_dir / path
    if path.suffix.lower() != ".pipe":
        raise ValueError(f"bob: script must be a .pipe file, got {raw} (bob render)")
    if not path.is_file():
        raise ValueError(f"bob: script not found: {raw} (bob render)")
    return path


def _name(params: Mapping[str, Any]) -> str:
    """The asset base name, matching the manifest pattern."""
    name = str(params["name"])
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"bob: name must match {NAME_RE.pattern}, got {name!r} (bob render)")
    return name


def _scratch(folder: Path, label: str) -> Path:
    """The scratch HOME for the engine: inside the run's output folder."""
    home = folder / f"bob-home-{label}"
    home.mkdir(parents=True, exist_ok=True)
    return home


def _tool(capability: str) -> dict[str, str]:
    """The record's tool: the engine the capability ran."""
    return dict(TOOLS[capability])


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    if req.capability != "bob.render":
        raise ValueError(f"bob: unknown capability: {req.capability} (bob render)")
    params = dict(req.inputs)
    _gate()
    script = _script(params, req.piece_dir)
    name = _name(params)
    options = _options(params)
    factor = script_factor(script.read_text(encoding="utf-8"))
    still = req.out_dir / f"{name}.png"
    anim = req.out_dir / f"{name}.{options.fmt}"
    home = _scratch(req.out_dir, name)
    with staged_engine(_model(req), home, script.parent) as binary:
        answer = evaluate(binary, script, home, frames=1, size=options.size, render=still)
        require_watertight(answer)
        evaluate(
            binary,
            script,
            home,
            frames=options.frames,
            fps=options.fps,
            size=options.size,
            render=anim,
        )
    if not still.is_file():
        raise RuntimeError(f"bob: the engine wrote no {name}.png")
    if not anim.is_file():
        raise RuntimeError(f"bob: the engine wrote no {name}.{options.fmt}")
    dims = png_size(still.read_bytes()[:24]) or (0, 0)
    properties = {
        **measure(answer, factor),
        "frames": options.frames,
        "format": options.fmt,
        "size": list(dims),
    }
    picked = {key: properties[key] for key in PROPERTIES}
    files = [("png", still), (options.fmt, anim)]
    return {
        "tool": _tool(req.capability),
        "assets": _assets(params, files, picked, [str(script)]),
    }


def _assets(
    params: Mapping[str, Any],
    files: list[tuple[str, Path]],
    properties: Mapping[str, Any],
    inputs: list[str],
) -> list[dict[str, Any]]:
    """One record per file: kind cad, every declared input as a hashed input."""
    base = {
        "name": str(params["name"]),
        "kind": "cad",
        "properties": dict(properties),
        "params": dict(params),
        "seed": None,
        "inputs": list(inputs),
    }
    return [{**base, "file": path.name, "mime": FILES[ext]} for ext, path in files]


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    _gate()
    script = _script(params, req.piece_dir)
    home = _scratch(req.out_dir, "verify")
    with staged_engine(_model(req), home, script.parent) as binary:
        assets = [_verify_asset(binary, home, params, script, path) for path in req.assets]
    return {"assets": assets}


def _verdict(file: str, passed: bool, metrics: dict[str, Any]) -> dict[str, Any]:
    """One asset's verdict, the same shape facet reads for every package."""
    return {"file": file, "passed": passed, "metrics": metrics, "thresholds": {}, "verifier": "bob"}


def _verify_asset(
    binary: Path, home: Path, params: Mapping[str, Any], script: Path, path: Path
) -> dict[str, Any]:
    """Run the checks; any failure becomes the verdict's reason, never a traceback."""
    try:
        metrics = _check_asset(binary, home, params, script, path)
    except (RuntimeError, ValueError, OSError) as exc:
        return _verdict(path.name, False, {"error": str(exc)})
    return _verdict(path.name, True, metrics)


def _check_asset(
    binary: Path, home: Path, params: Mapping[str, Any], script: Path, path: Path
) -> dict[str, Any]:
    """The engine's geometry first, then the asset's own container."""
    require_watertight(evaluate(binary, script, home, frames=1))
    data = path.read_bytes()
    suffix = path.suffix.lower()
    if suffix == ".png":
        return _check_still(binary, home, params, script, path, data)
    if suffix == ".gif":
        counted = bob_verify.gif_frames(data)
    elif suffix == ".y4m":
        counted = bob_verify.y4m_frames(data)
    else:
        raise ValueError(f"bob: unknown file type {path.suffix} (bob verify)")
    expected = _int_input(params, "frames", DEFAULT_FRAMES, 1, MAX_FRAMES)
    if counted != expected:
        raise ValueError(f"bob: {path.name} holds {counted} frames, the record says {expected}")
    return {"frames": counted, "bytes": len(data)}


def _check_still(
    binary: Path,
    home: Path,
    params: Mapping[str, Any],
    script: Path,
    path: Path,
    data: bytes,
) -> dict[str, Any]:
    """The still: a PNG of the recorded size, byte-identical to a fresh render."""
    dims = png_size(data)
    if dims is None:
        raise ValueError(f"bob: {path.name} is not a PNG")
    size = params.get("size")
    if size is not None:
        expected = parse_size(str(size))
        if dims != expected:
            raise ValueError(f"bob: {path.name} is {dims[0]}x{dims[1]}, the record says {size}")
    fresh = home / f"verify-{path.stem}.png"
    evaluate(binary, script, home, frames=1, size=None if size is None else str(size), render=fresh)
    if fresh.read_bytes() != data:
        raise ValueError(f"bob: {path.name} differs from a fresh render of the same script")
    return {"size": list(dims), "bytes": len(data)}


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    if req.capability != "bob.render":
        raise ValueError(f"bob: unknown capability: {req.capability} (bob render)")
    params = dict(req.inputs)
    _gate()
    script = _script(params, req.piece_dir)
    factor = script_factor(script.read_text(encoding="utf-8"))
    home = _scratch(req.out_dir, "preview")
    entries = []
    for path in req.assets:
        if path.suffix.lower() != ".png":
            raise ValueError(f"bob: {path.name}: preview the still (.png), not this (bob render)")
        with staged_engine(_model(req), home, script.parent) as binary:
            answer = evaluate(binary, script, home, frames=1)
        entries.append(_preview_still(req, path, measure(answer, factor)))
    return {"assets": entries}


def _preview_still(req: Request, path: Path, measured: Mapping[str, Any]) -> dict[str, Any]:
    """The still's preview document beside the asset, numbers in millimetres."""
    solid = {
        "valid": bool(measured["valid"]),
        "volume_mm3": float(measured["volume_mm3"]),
        "bbox_mm": [float(side) for side in measured["bbox_mm"]],
        "faces": int(measured["faces"]),
        "solids": int(measured["solids"]),
        "holes": [],
    }
    volume = f"{float(measured['volume_mm3']):,.0f}".replace(",", " ")
    data = {
        "preview": 1,
        "kind": "cad",
        "summary": f"{path.stem} · path-traced · {volume} mm³ · {int(measured['faces'])} faces",
        "solid": solid,
        "views": [{"file": path.name, "label": "path-traced still"}],
    }
    preview_name = f"{path.name}.preview.json"
    (req.out_dir / preview_name).write_text(
        json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
    )
    return {"file": path.name, "preview": preview_name, "images": [path.name]}


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [_doctor_platform(), _doctor_binary(req)]
    if req.depth == "full":
        checks.append(_doctor_render(req))
    return {"checks": checks}


def _doctor_verdict(name: str, ok: bool, detail: str) -> dict[str, Any]:
    """One doctor check; every failure names the fix."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else f"{FIX} (Linux x86_64)"}


def _doctor_platform() -> dict[str, Any]:
    system, machine = platform.system(), platform.machine()
    ok = system == "Linux" and machine == "x86_64"
    return _doctor_verdict("platform", ok, f"{system} {machine} (bob is Linux x86_64 only)")


def _doctor_binary(req: Request) -> dict[str, Any]:
    """The model is present, pinned, and answers --version with bob 1.3."""
    try:
        model = _model(req)
    except KeyError as exc:
        return _doctor_verdict("binary", False, f"bob: model not declared: {exc}")
    if not model.is_file():
        return _doctor_verdict("binary", False, f"bob: model file missing: {model}")
    digest = sha256_of(model)
    if digest != MODEL_SHA256:
        return _doctor_verdict("binary", False, f"bob: sha256 {digest} differs from the pin")
    try:
        with (
            tempfile.TemporaryDirectory(prefix="facet-bob-doctor-") as home,
            staged_engine(model, Path(home), Path(home)),
        ):
            pass
    except (RuntimeError, OSError) as exc:
        return _doctor_verdict("binary", False, str(exc))
    return _doctor_verdict("binary", True, f"{VERSION_LINE} answers --version")


def _doctor_render(req: Request) -> dict[str, Any]:
    """Full depth: a box evaluated by the engine answers ok."""
    try:
        with (
            tempfile.TemporaryDirectory(prefix="facet-bob-doctor-") as folder,
            staged_engine(_model(req), Path(folder), Path(folder)) as binary,
        ):
            pipe = Path(folder) / "a.pipe"
            pipe.write_text("a = box(1)\n", encoding="utf-8")
            evaluate(binary, pipe, Path(folder), frames=1)
    except (RuntimeError, OSError, KeyError) as exc:
        return _doctor_verdict("render", False, f"bob: render smoke test failed: {exc}")
    return _doctor_verdict("render", True, "eval of a box(1) script answers ok")


runner.main()
