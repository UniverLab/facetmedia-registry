"""The bob package runner: PBR path-traced stills and light animations on CPU.

Bob is experimental and Linux x86_64 only. Four verbs on the runner SDK
(``facet_runner_sdk``, copied into the environment at pull): ``run`` lints
the caller's pipe script, then feeds it to the pinned Bob binary on stdin,
rendering a path-traced ``<name>.png`` still plus a light animation
(``<name>.gif`` or ``<name>.y4m``) and reporting every file as a ``cad``
asset; ``verify`` re-runs lint and the geometric ``--json`` checks with no
Blender import; ``preview`` shapes the still into the ``cad`` preview
document; ``doctor`` probes the opt-in flag, the platform and the binary.

Every verb refuses to run unless the piece passes ``experimental=true``
on Linux x86_64, and every error names the experimental status. The pipe
script is code chosen by the caller and runs with the caller's rights
inside the package environment; facet only owns the engine flags. CPU
only: no GPU is ever requested, configured or required.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bob_pipe
from bob_pipe import BobError
from facet_runner_sdk import Request, Runner

runner = Runner()

#: The tool the capability runs, pinned by the manifest and the release.
TOOLS: dict[str, dict[str, str]] = {"bob.render": {"name": "bob", "version": "0.1.0"}}
#: What each run writes: extension -> mime, in asset order. The still is required.
FILES: dict[str, str] = {
    "png": "image/png",
    "gif": "image/gif",
    "y4m": "video/yuv4mpeg",
}
#: The still's own properties; the animation repeats them.
PROPERTIES = ("volume_mm3", "bbox_mm", "faces", "solids", "frames", "format")
#: The PATH name the engine binary answers to. One build only: Linux x86_64.
BINARY_NAMES = ("bob",)
#: The environment variable naming an explicit engine binary.
BINARY_ENV = "BOB_EXE"
#: The pinned engine release the manifest's model tracks.
ENGINE_VERSION = "0.1.0"
#: The animation containers one run can write.
FORMATS = ("gif", "y4m")
#: The default frame count, and the most frames one light animation may hold.
DEFAULT_FRAMES = 24
MAX_FRAMES = 240


def _tool(capability: str) -> dict[str, str]:
    """The record's tool: the engine the capability actually ran."""
    return dict(TOOLS[capability])


def _require_experimental(params: Mapping[str, Any]) -> None:
    """The opt-in gate: ``experimental=true`` or the run is refused."""
    if params.get("experimental") is True:
        return
    raise RuntimeError(
        "bob is experimental and Linux x86_64 only: pass experimental=true to opt in to bob.render"
    )


def _require_linux_x86_64() -> None:
    """The platform gate: Linux x86_64 only, even when opted in."""
    system, machine = platform.system(), platform.machine()
    if system == "Linux" and machine == "x86_64":
        return
    raise RuntimeError(
        "bob is experimental and Linux x86_64 only: "
        f"refusing {system} {machine}; pass experimental=true on Linux x86_64"
    )


def _gate(params: Mapping[str, Any]) -> None:
    """Both gates, first in every verb: the flag, then the platform."""
    _require_experimental(params)
    _require_linux_x86_64()


def _resolve_binary() -> Path:
    """The engine binary: BOB_EXE first, then PATH; missing is an error."""
    explicit = os.environ.get(BINARY_ENV, "").strip()
    if explicit:
        candidate = Path(explicit)
        if candidate.is_file():
            return candidate
        raise RuntimeError(f"{BINARY_ENV} names no file: {explicit} (experimental bob)")
    for name in BINARY_NAMES:
        found = shutil.which(name)
        if found:
            return Path(found)
    names = "/".join(BINARY_NAMES)
    raise RuntimeError(
        f"bob {ENGINE_VERSION}+ not found (env {BINARY_ENV}, PATH {names} empty); "
        "fix: facet pull bob (experimental)"
    )


def _facet_home(out_dir: Path, name: str) -> Path:
    """Scratch FACET_HOME for the engine: long, unique, beside the assets."""
    home = out_dir / f"facet-home-bob-{name}-scratch"
    home.mkdir(parents=True, exist_ok=True)
    return home


def _resolve_input(raw: Any, piece_dir: Path, field: str) -> Path:
    """A declared input file, resolved against the piece dir; missing is an error."""
    if not isinstance(raw, str) or not raw:
        raise ValueError(f"{field} must be a non-empty path string (experimental bob render)")
    path = Path(raw)
    if not path.is_absolute():
        path = piece_dir / path
    if not path.is_file():
        raise ValueError(f"{field} not found: {raw} (experimental bob render)")
    return path


def _render_options(params: Mapping[str, Any]) -> tuple[int, str]:
    """The animation options: validated frame count and container."""
    try:
        frames = int(params.get("frames", DEFAULT_FRAMES))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"frames must be an integer (experimental bob render): {exc}") from exc
    if not 1 <= frames <= MAX_FRAMES:
        raise ValueError(f"frames must be 1..{MAX_FRAMES}, got {frames} (experimental bob render)")
    fmt = str(params.get("format", "gif"))
    if fmt not in FORMATS:
        raise ValueError(f"unknown format: {fmt} (experimental bob render; want gif or y4m)")
    return frames, fmt


def _lint(binary: Path, pipe_path: Path, home: Path) -> dict[str, Any]:
    """The engine's geometric lint report: parts, volume, faces, bbox."""
    try:
        done = bob_pipe.run_bob(binary, ["lint", "--json", str(pipe_path)], b"", home)
    except BobError as exc:
        raise RuntimeError(f"{exc} (experimental bob render)") from exc
    try:
        payload = json.loads(done.stdout)
    except ValueError as exc:
        raise RuntimeError(f"bob lint output is not JSON (experimental bob render): {exc}") from exc
    if not isinstance(payload, Mapping):
        raise RuntimeError("bob lint output is not an object (experimental bob render)")
    errors = payload.get("errors") or []
    if errors:
        joined = "; ".join(str(item) for item in errors)
        raise RuntimeError(f"bob lint failed (experimental bob render): {joined}")
    parts = payload.get("parts") or []
    if not isinstance(parts, list) or not parts:
        raise RuntimeError("bob lint reported no parts (experimental bob render)")
    volume = sum(float(part.get("volume_mm3", 0.0)) for part in parts)
    solids = sum(int(part.get("solids", 1)) for part in parts)
    if volume <= 0 or solids <= 0:
        raise RuntimeError("bob lint reported no geometry (experimental bob render)")
    first = parts[0]
    return {
        "volume_mm3": volume,
        "solids": solids,
        "faces": int(first.get("faces", 0)),
        "bbox_mm": [float(side) for side in first.get("bbox_mm", [])],
    }


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    if req.capability != "bob.render":
        raise ValueError(f"unknown capability: {req.capability} (experimental bob render)")
    params = dict(req.inputs)
    _gate(params)
    pipe_path = _resolve_input(params.get("script"), req.piece_dir, "script")
    name = str(params["name"])
    frames, fmt = _render_options(params)
    binary = _resolve_binary()
    home = _facet_home(req.out_dir, name)
    pipe = pipe_path.read_bytes()
    measured = _lint(binary, pipe_path, home)
    still = req.out_dir / f"{name}.png"
    anim = req.out_dir / f"{name}.{fmt}"
    try:
        bob_pipe.run_bob(binary, ["render", "--still", str(still)], pipe, home)
        bob_pipe.run_bob(
            binary,
            ["render", "--anim", str(anim), "--frames", str(frames), "--format", fmt],
            pipe,
            home,
        )
    except BobError as exc:
        raise RuntimeError(f"{exc} (experimental bob render)") from exc
    if not still.is_file():
        raise RuntimeError(f"{name}.png: engine wrote no still (experimental bob render)")
    if not anim.is_file():
        raise RuntimeError(f"{name}.{fmt}: engine wrote no animation (experimental bob render)")
    properties = {**measured, "frames": frames, "format": fmt}
    picked = {key: properties[key] for key in PROPERTIES}
    files = [(extension, req.out_dir / f"{name}.{extension}") for extension in ("png", fmt)]
    return {
        "tool": _tool(req.capability),
        "assets": _assets(params, files, picked, [str(pipe_path)]),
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
    return [{**base, "file": path.name, "mime": FILES[extension]} for extension, path in files]


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    _gate(params)
    return {"assets": [_verify_asset(params, path, req.piece_dir) for path in req.assets]}


def _verify_asset(params: Mapping[str, Any], path: Path, piece_dir: Path) -> dict[str, Any]:
    """The geometry carries the verdict; each container must parse."""
    checks = {
        ".png": lambda: _verify_still(params, path, piece_dir),
        ".gif": lambda: _verify_anim(params, path, piece_dir),
        ".y4m": lambda: _verify_anim(params, path, piece_dir),
    }
    check = checks.get(path.suffix.lower())
    if check is None:
        return _verdict(
            path.name, False, {"error": f"unknown file type {path.suffix} (experimental)"}, "bob"
        )
    return check()


def _verdict(
    file: str, passed: bool, metrics: dict[str, Any], verifier: str, thresholds: Any = None
) -> dict[str, Any]:
    """One asset's verdict."""
    return {
        "file": file,
        "passed": passed,
        "metrics": metrics,
        "thresholds": thresholds or {},
        "verifier": verifier,
    }


def _measure(params: Mapping[str, Any], path: Path, piece_dir: Path) -> dict[str, Any]:
    """Re-run lint on the piece script; failures become verdict metrics."""
    binary = _resolve_binary()
    script = _resolve_input(params.get("script"), piece_dir, "script")
    home = _facet_home(path.parent, f"verify-{path.stem}")
    return _lint(binary, script, home)


def _geometry_metrics(measured: Mapping[str, Any]) -> dict[str, Any]:
    """The shared geometry metrics every bob verdict carries."""
    return {
        "solids": int(measured["solids"]),
        "faces": int(measured["faces"]),
        "volume_mm3": float(measured["volume_mm3"]),
        "bbox_mm": [float(side) for side in measured["bbox_mm"]],
    }


def _verify_still(params: Mapping[str, Any], path: Path, piece_dir: Path) -> dict[str, Any]:
    """The still: lint geometry plus the PNG magic."""
    try:
        measured = _measure(params, path, piece_dir)
    except (RuntimeError, ValueError, OSError) as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "bob")
    try:
        head = path.read_bytes()[:8]
    except OSError as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "bob")
    ok = head == b"\x89PNG\r\n\x1a\n"
    return _verdict(
        path.name, ok, {**_geometry_metrics(measured), "bytes": path.stat().st_size}, "bob"
    )


def _verify_anim(params: Mapping[str, Any], path: Path, piece_dir: Path) -> dict[str, Any]:
    """The animation: lint geometry plus the GIF or Y4M magic."""
    try:
        measured = _measure(params, path, piece_dir)
    except (RuntimeError, ValueError, OSError) as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "bob")
    try:
        head = path.read_bytes()[:10]
    except OSError as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "bob")
    magic = head[:6] in (b"GIF87a", b"GIF89a") or head[:9] == b"YUV4MPEG2"
    metrics = {**_geometry_metrics(measured), "bytes": path.stat().st_size}
    return _verdict(path.name, bool(magic), metrics, "bob")


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    if req.capability != "bob.render":
        raise ValueError(f"unknown capability: {req.capability} (experimental bob render)")
    _gate(dict(req.inputs))
    entries = []
    for path in req.assets:
        if path.suffix.lower() != ".png":
            raise ValueError(
                f"{path.name}: preview the still (.png), not this (experimental bob render)"
            )
        entries.append(_preview_still(req, path))
    return {"assets": entries}


def _preview_still(req: Request, path: Path) -> dict[str, Any]:
    """The still's data plus its preview beside the asset, in milliseconds."""
    params = dict(req.inputs)
    measured = _measure(params, path, req.piece_dir)
    solid = {
        "valid": bool(measured.get("solids", 0) > 0),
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
    checks = [_doctor_experimental(), _doctor_platform(), _doctor_binary()]
    if req.depth == "full":
        checks.append(_doctor_lint())
    return {"checks": checks}


def _doctor_verdict(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """One doctor check; every failure names what fixes the environment."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _doctor_experimental() -> dict[str, Any]:
    """The opt-in itself: bob stays experimental until the flag says otherwise."""
    return _doctor_verdict(
        "experimental",
        True,
        "bob is experimental and Linux x86_64 only: pass experimental=true to opt in",
    )


def _doctor_platform() -> dict[str, Any]:
    """The only supported platform: Linux x86_64, even when opted in."""
    system, machine = platform.system(), platform.machine()
    if system == "Linux" and machine == "x86_64":
        return _doctor_verdict("platform", True, "Linux x86_64 answers the experimental bob gate")
    return _doctor_verdict(
        "platform",
        False,
        f"bob is experimental and Linux x86_64 only: refusing {system} {machine}",
        "run on Linux x86_64 (experimental bob has no other build)",
    )


def _doctor_binary() -> dict[str, Any]:
    """The engine answers --version with the pinned release."""
    try:
        binary = _resolve_binary()
    except RuntimeError as exc:
        return _doctor_verdict("bob", False, str(exc), "facet pull bob (experimental)")
    try:
        with tempfile.TemporaryDirectory(prefix="facet-home-bob-doctor-") as folder:
            done = bob_pipe.run_bob(binary, ["--version"], b"", Path(folder), 30.0)
    except BobError as exc:
        return _doctor_verdict(
            "bob", False, f"{exc} (experimental)", "facet pull bob (experimental)"
        )
    version = done.stdout.strip().split()[-1] if done.stdout.strip() else "unknown"
    if ENGINE_VERSION not in version:
        return _doctor_verdict(
            "bob",
            False,
            f"bob {version} found, needs {ENGINE_VERSION}+ (experimental)",
            "facet pull bob (experimental)",
        )
    return _doctor_verdict("bob", True, f"bob {version} answers --version (experimental)")


def _doctor_lint() -> dict[str, Any]:
    """Full depth: lint a 10 mm box and read back one watertight part."""
    try:
        binary = _resolve_binary()
        _require_linux_x86_64()
    except RuntimeError as exc:
        return _doctor_verdict("lint", False, str(exc), "facet pull bob (experimental)")
    try:
        with tempfile.TemporaryDirectory(prefix="facet-doctor-bob-") as folder:
            pipe = Path(folder) / "doctor.pipe"
            pipe.write_text("box(10, 10, 10)\n", encoding="utf-8")
            home = Path(folder) / "facet-home-bob-doctor-scratch"
            home.mkdir()
            report = _lint(binary, pipe, home)
            ok = report.get("solids", 0) == 1
    except (RuntimeError, OSError) as exc:
        return _doctor_verdict(
            "lint", False, f"lint smoke test failed: {exc}", "facet pull bob (experimental)"
        )
    detail = "lint reads a 10 mm box as one watertight part (experimental)"
    return _doctor_verdict("lint", bool(ok), detail, "" if ok else "facet pull bob (experimental)")


runner.main()
