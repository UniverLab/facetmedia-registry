"""The sculta package runner: watertight parts from Sculta-Pipe, checked.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull): ``run`` lints the caller's pipe script, then feeds it
to the pinned Sculta binary on stdin, exports STEP B-rep AP214 plus GLB, STL,
OBJ and SVG, measures before shipping and reports every file as a ``cad``
asset; ``verify``
re-runs lint and the STEP measurement with the expected solid count, volume
and bounding box against the piece's expectations; ``preview`` renders the
quad 4-view PNG and the SVG blueprint in milliseconds; ``doctor`` probes the
binary at ``quick`` and ``full`` depth.

The pipe script is code chosen by the caller and runs with the caller's
rights inside the package environment; facet only owns the engine flags.
CPU only: no GPU is ever requested, configured or required.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sculta_check
import sculta_export
import sculta_pipe
import sculta_view
from facet_runner_sdk import Request, Runner

runner = Runner()

#: The tool the capability runs, pinned by the manifest and the release.
TOOLS: dict[str, dict[str, str]] = {"sculta.model": {"name": "sculta", "version": "0.4.7"}}
#: What each run writes: extension -> mime, in asset order. STEP is required.
FILES: dict[str, str] = {
    "step": "model/step",
    "glb": "model/gltf-binary",
    "stl": "model/stl",
    "obj": "model/obj",
    "svg": "image/svg+xml",
}
#: The STEP asset's own properties; the derived views repeat them.
PROPERTIES = ("volume_mm3", "bbox_mm", "faces", "solids")
#: The PATH names the engine binary answers to.
BINARY_NAMES = ("sculta", "sculta.exe")
#: The environment variable naming an explicit engine binary.
BINARY_ENV = "SCULTA_EXE"
#: The pinned engine release the manifest's models track.
ENGINE_VERSION = "0.4.7"


def _tool(capability: str) -> dict[str, str]:
    """The record's tool: the engine the capability actually ran."""
    return dict(TOOLS[capability])


def _resolve_binary() -> Path:
    """The engine binary: SCULTA_EXE first, then PATH; missing is an error."""
    explicit = os.environ.get(BINARY_ENV, "").strip()
    if explicit:
        candidate = Path(explicit)
        if candidate.is_file():
            return candidate
        raise RuntimeError(f"{BINARY_ENV} names no file: {explicit}")
    for name in BINARY_NAMES:
        found = shutil.which(name)
        if found:
            return Path(found)
    names = "/".join(BINARY_NAMES)
    raise RuntimeError(
        f"sculta {ENGINE_VERSION}+ not found (env {BINARY_ENV}, PATH {names} empty); "
        "fix: facet pull sculta"
    )


def _facet_home(out_dir: Path, name: str) -> Path:
    """Scratch FACET_HOME for the engine: long, unique, beside the assets."""
    home = out_dir / f"facet-home-sculta-{name}-scratch"
    home.mkdir(parents=True, exist_ok=True)
    return home


def _resolve_input(raw: Any, piece_dir: Path, field: str) -> Path:
    """A declared input file, resolved against the piece dir; missing is an error."""
    if not isinstance(raw, str) or not raw:
        raise ValueError(f"{field} must be a non-empty path string")
    path = Path(raw)
    if not path.is_absolute():
        path = piece_dir / path
    if not path.is_file():
        raise ValueError(f"{field} not found: {raw}")
    return path


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    if req.capability != "sculta.model":
        raise ValueError(f"unknown capability: {req.capability}")
    params = dict(req.inputs)
    pipe_path = _resolve_input(params.get("script"), req.piece_dir, "script")
    name = str(params["name"])
    binary = _resolve_binary()
    home = _facet_home(req.out_dir, name)
    try:
        linted_volume = sculta_check.lint_volume(binary, pipe_path, home)
        shipped = sculta_export.export_all(binary, pipe_path.read_bytes(), req.out_dir, name, home)
        step = shipped["step"]
        assert step is not None
        measured = {"volume_mm3": linted_volume, **sculta_check.measure_step(step)}
    except (
        sculta_pipe.ScultaError,
        sculta_check.ScultaCheckError,
        sculta_export.ScultaExportError,
    ) as exc:
        raise RuntimeError(str(exc)) from exc
    properties = {key: measured[key] for key in PROPERTIES}
    files = [
        (extension, req.out_dir / f"{name}.{extension}")
        for extension in FILES
        if shipped.get(extension) is not None
    ]
    return {
        "tool": _tool(req.capability),
        "assets": _assets(params, files, properties, [str(pipe_path)]),
    }


def _assets(
    params: Mapping[str, Any],
    files: Sequence[tuple[str, Path]],
    properties: Mapping[str, Any],
    inputs: Sequence[str],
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
    return {"assets": [_verify_asset(params, path, req.piece_dir) for path in req.assets]}


def _verify_asset(params: Mapping[str, Any], path: Path, piece_dir: Path) -> dict[str, Any]:
    """The STEP carries the verification; the derived views must parse."""
    checks = {
        ".step": lambda: _verify_step(params, path, piece_dir),
        ".glb": lambda: _verify_glb(path),
        ".stl": lambda: _verify_stl(path),
        ".obj": lambda: _verify_obj(path),
        ".svg": lambda: _verify_svg(path),
    }
    check = checks.get(path.suffix.lower())
    if check is None:
        return _verdict(path.name, False, {"error": f"unknown file type {path.suffix}"}, "sculta")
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
    """Re-run lint plus the STEP scan; failures become verdict metrics."""
    binary = _resolve_binary()
    script = _resolve_input(params.get("script"), piece_dir, "script")
    home = _facet_home(path.parent, f"verify-{path.stem}")
    return sculta_check.inspect_lint(binary, script, path, home)


def _verify_step(params: Mapping[str, Any], path: Path, piece_dir: Path) -> dict[str, Any]:
    """The STEP: AP214 magic, expected solid count, volume and bbox."""
    facts = sculta_check.sniff_step(path)
    if not facts["is_step"]:
        problem = facts.get("error") or "not a STEP file"
        return _verdict(path.name, False, {"error": problem}, "sculta")
    if not facts["is_ap214"]:
        return _verdict(path.name, False, {"error": "STEP is not AP214 B-rep"}, "sculta")
    try:
        measured = _measure(params, path, piece_dir)
    except (RuntimeError, ValueError, OSError) as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "sculta")
    return _apply_expectations(params, path, measured)


def _apply_expectations(
    params: Mapping[str, Any], path: Path, measured: Mapping[str, Any]
) -> dict[str, Any]:
    """The measured STEP against the piece's solid, volume and bbox wishes."""
    expected_solids = int(params.get("expect-solids", 1))
    found_solids = int(measured["solids"])
    metrics: dict[str, Any] = {
        "solids": found_solids,
        "faces": int(measured["faces"]),
        "volume_mm3": float(measured["volume_mm3"]),
        "bbox_mm": [float(side) for side in measured["bbox_mm"]],
        "expected_solids": expected_solids,
    }
    thresholds: dict[str, Any] = {
        "expect_solids": expected_solids,
        "volume_rel_tol": None,
        "bbox_abs_tol_mm": None,
    }
    passed = found_solids == expected_solids
    if not passed:
        metrics["error"] = f"expected {expected_solids} solid(s), found {found_solids}"
    passed = _check_volume(params, float(measured["volume_mm3"]), metrics, thresholds, passed)
    passed = _check_bbox(params, metrics["bbox_mm"], metrics, thresholds, passed)
    return _verdict(path.name, passed, metrics, "sculta", thresholds)


def _check_volume(
    params: Mapping[str, Any],
    measured: float,
    metrics: dict[str, Any],
    thresholds: dict[str, Any],
    passed: bool,
) -> bool:
    """Fold the volume expectation into the STEP verdict."""
    raw = params.get("expect-volume-mm3")
    if raw is None:
        return passed
    wanted = float(raw)
    if wanted <= 0:
        metrics["error"] = "expect-volume-mm3 must be positive"
        return False
    tolerance = float(params.get("volume-rel-tol", 0.001))
    difference = abs(measured - wanted) / wanted
    metrics["volume_diff_rel"] = round(difference, 6)
    thresholds["volume_rel_tol"] = tolerance
    if difference > tolerance:
        metrics["error"] = f"volume off by {difference:.4%}"
        return False
    return passed


def _check_bbox(
    params: Mapping[str, Any],
    measured: Sequence[float],
    metrics: dict[str, Any],
    thresholds: dict[str, Any],
    passed: bool,
) -> bool:
    """Fold the bounding-box expectation into the STEP verdict."""
    raw = params.get("expect-bbox-mm")
    if raw is None:
        return passed
    wanted = _expected_bbox(raw)
    if wanted is None:
        metrics["error"] = "expect-bbox-mm must be one {x, y, z} item"
        return False
    tolerance = float(params.get("bbox-abs-tol-mm", 0.01))
    differences = [abs(float(side) - want) for side, want in zip(measured, wanted, strict=True)]
    metrics["bbox_diff_mm"] = [round(difference, 6) for difference in differences]
    thresholds["bbox_abs_tol_mm"] = tolerance
    if any(difference > tolerance for difference in differences):
        metrics["error"] = f"bbox off by {metrics['bbox_diff_mm']} mm"
        return False
    return passed


def _expected_bbox(value: Any) -> tuple[float, float, float] | None:
    """The piece's expected bbox as ``[x, y, z]``; ``None`` when malformed.

    The manifest's schema language only describes an array as a list of
    objects (core ``docs/registry.md``), so a validated piece carries
    ``[{x, y, z}]`` and never a flat ``[x, y, z]``.
    """
    if not isinstance(value, list) or len(value) != 1 or not isinstance(value[0], Mapping):
        return None
    item = value[0]
    try:
        return (float(item["x"]), float(item["y"]), float(item["z"]))
    except (KeyError, TypeError, ValueError):
        return None


#: The first four bytes of every binary glTF file.
GLB_MAGIC = b"glTF"


def _verify_glb(path: Path) -> dict[str, Any]:
    """A glb passes when it exists, is non-empty and starts with the glTF magic."""
    try:
        head = path.read_bytes()[:4]
    except OSError as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "sculta-derived")
    return _verdict(path.name, head == GLB_MAGIC, {"bytes": path.stat().st_size}, "sculta-derived")


def _verify_stl(path: Path) -> dict[str, Any]:
    """An STL passes when it meshes to at least one triangle."""
    try:
        triangles = _stl_triangles(path)
    except OSError as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "sculta-derived")
    return _verdict(path.name, triangles > 0, {"triangles": triangles}, "sculta-derived")


def _stl_triangles(path: Path) -> int:
    """Triangle count: ASCII facet lines, or the binary body size."""
    raw = path.read_bytes()
    if raw.startswith(b"solid") and b"facet normal" in raw:
        return raw.count(b"facet normal")
    body = len(raw) - 84
    return max(body // 50, 0) if body > 0 else 0


def _verify_obj(path: Path) -> dict[str, Any]:
    """An OBJ passes when it carries vertices and faces."""
    try:
        lines = path.read_text(encoding="utf-8", errors="strict").splitlines()
    except (OSError, ValueError) as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "sculta-derived")
    vertices = sum(1 for line in lines if line.startswith("v "))
    faces = sum(1 for line in lines if line.startswith("f "))
    metrics = {"vertices": vertices, "faces": faces}
    return _verdict(path.name, vertices > 0 and faces > 0, metrics, "sculta-derived")


def _verify_svg(path: Path) -> dict[str, Any]:
    """An SVG view passes when it parses as XML with an <svg> root."""
    try:
        root = ET.fromstring(path.read_bytes())
    except (OSError, ET.ParseError) as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "sculta-derived")
    ok = root.tag in {"{http://www.w3.org/2000/svg}svg", "svg"}
    return _verdict(path.name, ok, {"bytes": path.stat().st_size}, "sculta-derived")


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    if req.capability != "sculta.model":
        raise ValueError(f"unknown capability: {req.capability}")
    entries = []
    for path in req.assets:
        if path.suffix.lower() != ".step":
            raise ValueError(f"{path.name}: preview the STEP (.step), not this")
        entries.append(_preview_step(req, path))
    return {"assets": entries}


def _preview_step(req: Request, path: Path) -> dict[str, Any]:
    """The STEP's data plus its quad 4-view and blueprint, rendered in ms."""
    params = dict(req.inputs)
    pipe_path = _resolve_input(params.get("script"), req.piece_dir, "script")
    binary = _resolve_binary()
    home = _facet_home(req.out_dir, f"preview-{path.stem}")
    try:
        measured = sculta_check.inspect_lint(binary, pipe_path, path, home)
        data, images = sculta_view.preview_4view(
            binary, pipe_path.read_bytes(), path.stem, measured, req.out_dir, home
        )
    except (
        sculta_pipe.ScultaError,
        sculta_check.ScultaCheckError,
        sculta_export.ScultaExportError,
    ) as exc:
        raise RuntimeError(str(exc)) from exc
    preview_name = f"{path.name}.preview.json"
    (req.out_dir / preview_name).write_text(
        json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
    )
    return {"file": path.name, "preview": preview_name, "images": images}


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [_doctor_binary()]
    if req.depth == "full":
        checks.append(_doctor_lint())
    return {"checks": checks}


def _doctor_verdict(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """One doctor check; every failure names what fixes the environment."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _doctor_binary() -> dict[str, Any]:
    """The engine answers --version with the pinned release."""
    try:
        binary = _resolve_binary()
    except RuntimeError as exc:
        return _doctor_verdict("sculta", False, str(exc), "facet pull sculta")
    try:
        with tempfile.TemporaryDirectory(prefix="facet-home-sculta-doctor-") as folder:
            done = sculta_pipe.run_pipe(binary, ["--version"], b"", Path(folder), 30.0)
    except sculta_pipe.ScultaError as exc:
        return _doctor_verdict("sculta", False, str(exc), "facet pull sculta")
    version = done.stdout.strip().split()[-1] if done.stdout.strip() else "unknown"
    if ENGINE_VERSION not in version:
        return _doctor_verdict(
            "sculta",
            False,
            f"sculta {version} found, needs {ENGINE_VERSION}+",
            "facet pull sculta",
        )
    return _doctor_verdict("sculta", True, f"sculta {version} answers --version")


def _doctor_lint() -> dict[str, Any]:
    """Full depth: lint a 10 mm box and read back one watertight part."""
    try:
        binary = _resolve_binary()
    except RuntimeError as exc:
        return _doctor_verdict("lint", False, str(exc), "facet pull sculta")
    try:
        with tempfile.TemporaryDirectory(prefix="facet-doctor-sculta-") as folder:
            pipe = Path(folder) / "doctor.pipe"
            pipe.write_text("box(10, 10, 10)\n", encoding="utf-8")
            home = Path(folder) / "facet-home-sculta-doctor-scratch"
            home.mkdir()
            report = sculta_check.run_lint(binary, pipe, home, 30.0)
            parts = report.get("parts") or []
            ok = not report.get("errors") and len(parts) == 1
    except (sculta_check.ScultaCheckError, OSError) as exc:
        return _doctor_verdict("lint", False, f"lint smoke test failed: {exc}", "facet pull sculta")
    detail = "lint reads a 10 mm box as one watertight part"
    return _doctor_verdict("lint", bool(ok), detail, "" if ok else "facet pull sculta")


runner.main()
