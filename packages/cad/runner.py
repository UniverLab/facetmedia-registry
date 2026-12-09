"""The cad package runner: 3D parts and 2D plans from scripts, checked.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull): ``run`` executes the caller's CadQuery or ezdxf
script unchanged inside the package environment, completes the exports the
script left out and reports every file as a ``cad`` asset; ``verify``
re-imports the STEP (valid, the expected solid count, volume and bounding
box against the piece's expectations) or audits the DXF (header units,
undefined table references, zero errors, zero fixes, every expected layer
present); ``preview`` writes the CAD preview file with a
shaded view; ``doctor`` checks the tools at ``quick`` and ``full`` depth.

The script is code chosen by the caller and runs with the caller's rights
inside the package environment, exactly as ``uv run`` would; facet does not
sandbox it further.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import extrude
import extrude_check
import occlab
import sheets
from facet_runner_sdk import Request, Runner

runner = Runner()

#: The tool each capability runs, pinned by the manifest and the lock.
TOOLS: dict[str, dict[str, str]] = {
    "cad.solid": {"name": "cadquery", "version": "2.8.0"},
    "cad.drawing": {"name": "ezdxf", "version": "1.4.4"},
    "cad.sheets": {"name": "ezdxf", "version": "1.4.4"},
    "cad.extrude": {"name": "mapbox-earcut", "version": "2.1.0"},
}
#: What each capability writes: extension -> mime, in asset order.
SOLID_FILES: dict[str, str] = {"step": "model/step", "stl": "model/stl", "svg": "image/svg+xml"}
#: Written only when the script wrote it: extension -> mime. Never required.
OPTIONAL_SOLID_FILES: dict[str, str] = {"glb": "model/gltf-binary"}
DRAWING_FILES: dict[str, str] = {
    "dxf": "image/vnd.dxf",
    "svg": "image/svg+xml",
    "png": "image/png",
}
#: The STEP asset's own properties; the derived views repeat them.
SOLID_PROPERTIES = ("volume_mm3", "bbox_mm", "faces", "solids")
#: The stderr tail a failed script reports as the runner error.
STDERR_TAIL_CHARS = 2000
#: The manifest's host hint, repeated for a broken environment.
DEFAULT_HOST_HINT = "sudo apt install libgl1 libx11-6"


def _tool(capability: str) -> dict[str, str]:
    """The record's tool: the kernel the capability actually ran."""
    return dict(TOOLS[capability])


def _manifest() -> dict[str, Any]:
    """The parsed package.toml, for the doctor's host hint."""
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _host_hint() -> str:
    """What the manifest tells a machine missing a host library."""
    try:
        return str(_manifest()["requirements"]["host_hint"]) or DEFAULT_HOST_HINT
    except (OSError, ValueError, KeyError):
        return DEFAULT_HOST_HINT


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    if req.capability == "cad.solid":
        return _run_solid(req, params)
    if req.capability == "cad.drawing":
        return _run_drawing(req, params)
    if req.capability == "cad.sheets":
        return sheets.run_sheets(params, req.out_dir, req.piece_dir, _tool(req.capability))
    if req.capability == "cad.extrude":
        return extrude.run_extrude(params, req.out_dir, req.piece_dir, _tool(req.capability))
    raise ValueError(f"unknown capability: {req.capability}")


def _execute(
    script: Path,
    stem: Path,
    extra_args: Sequence[str] = (),
    extra_env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the caller's script unchanged: env interpreter, isolated, own group.

    The script's prints go to the log; a non-zero exit is a runner error
    carrying the script's stderr tail.
    """
    done = subprocess.run(
        [sys.executable, "-I", str(script), str(stem), *extra_args],
        cwd=script.parent,
        capture_output=True,
        text=True,
        start_new_session=True,
        check=False,
        env={**os.environ, **extra_env} if extra_env is not None else None,
    )
    if done.stdout:
        print(done.stdout, end="")
    if done.returncode != 0:
        raise RuntimeError(f"{script.name} exited {done.returncode}: {_tail(done.stderr)}")
    return done


def _tail(text: str | None) -> str:
    """The last STDERR_TAIL_CHARS of a script's stderr, stripped."""
    return (text or "")[-STDERR_TAIL_CHARS:].strip()


def _require(stem: Path, extension: str, done: subprocess.CompletedProcess[str]) -> Path:
    """A file the script had to write; missing is a runner error with its stderr."""
    path = stem.with_suffix(f".{extension}")
    if not path.is_file():
        raise RuntimeError(f"{stem.name}.script wrote no .{extension}: {_tail(done.stderr)}")
    return path


def _optional_files(stem: Path) -> list[tuple[str, Path, str]]:
    """Files the script may have written: only those present on disk."""
    return [
        (extension, stem.with_suffix(f".{extension}"), mime)
        for extension, mime in OPTIONAL_SOLID_FILES.items()
        if stem.with_suffix(f".{extension}").is_file()
    ]


def _run_solid(req: Request, params: dict[str, Any]) -> dict[str, Any]:
    """The script's STEP, then the STL and SVG views it left out, plus its glb."""
    script = Path(str(params["script"]))
    stem = req.out_dir / str(params["name"])
    done = _execute(script, stem)
    step = _require(stem, "step", done)
    shape = occlab.import_step(step)
    stl = stem.with_suffix(".stl")
    if not stl.is_file():
        occlab.export_stl(shape, stl)
    svg = stem.with_suffix(".svg")
    if not svg.is_file():
        occlab.export_svg(shape, svg)
    measured = occlab.measure(shape)
    properties = {key: measured[key] for key in SOLID_PROPERTIES}
    files = [
        (extension, stem.with_suffix(f".{extension}"), mime)
        for extension, mime in SOLID_FILES.items()
    ]
    files += _optional_files(stem)
    return {
        "tool": _tool(req.capability),
        "assets": _assets(params, files, properties, [str(script)]),
    }


def _resolve_input_path(raw: Any, piece_dir: Path, field: str) -> Path:
    """A declared input file, resolved against the piece dir; missing is an error."""
    if not isinstance(raw, str) or not raw:
        raise ValueError(f"{field} must be a non-empty path string")
    path = Path(raw)
    if not path.is_absolute():
        path = piece_dir / path
    if not path.is_file():
        raise ValueError(f"{field} not found: {raw}")
    return path


def _run_drawing(req: Request, params: dict[str, Any]) -> dict[str, Any]:
    """The script's DXF, then the SVG and PNG views it left out."""
    script = Path(str(params["script"]))
    stem = req.out_dir / str(params["name"])
    raw_dxf = params.get("dxf")
    base_dxf = _resolve_input_path(raw_dxf, req.piece_dir, "dxf") if raw_dxf is not None else None
    raw_inputs = params.get("inputs") or []
    if isinstance(raw_inputs, str | bytes) or not isinstance(raw_inputs, Sequence):
        raise ValueError("inputs must be a list of path strings")
    extra_inputs = [_resolve_input_path(item, req.piece_dir, "inputs") for item in raw_inputs]
    extra_args = [str(base_dxf)] if base_dxf is not None else []
    extra_env: dict[str, str] = {}
    if base_dxf is not None:
        extra_env["FACET_BASE_DXF"] = str(base_dxf)
    if extra_inputs:
        extra_env["FACET_INPUTS"] = os.pathsep.join(str(path) for path in extra_inputs)
    done = _execute(script, stem, extra_args, extra_env or None)
    dxf = _require(stem, "dxf", done)
    document = occlab.read_dxf(dxf)
    svg = stem.with_suffix(".svg")
    if not svg.is_file():
        occlab.render_dxf_svg(document, svg)
    png = stem.with_suffix(".png")
    if not png.is_file():
        occlab.render_dxf_png(document, png)
    properties = occlab.dxf_data(document, occlab.audit_dxf(document))
    files = [
        (extension, stem.with_suffix(f".{extension}"), mime)
        for extension, mime in DRAWING_FILES.items()
    ]
    all_inputs = [str(script)]
    if base_dxf is not None:
        all_inputs.append(str(base_dxf))
    all_inputs.extend(str(path) for path in extra_inputs)
    return {"tool": _tool(req.capability), "assets": _assets(params, files, properties, all_inputs)}


def _assets(
    params: Mapping[str, Any],
    files: Sequence[tuple[str, Path, str]],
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
    return [{**base, "file": path.name, "mime": mime} for _extension, path, mime in files]


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    return {
        "assets": [
            _verify_asset(params, path, req.capability, req.piece_dir) for path in req.assets
        ]
    }


def _verify_asset(
    params: Mapping[str, Any],
    path: Path,
    capability: str = "",
    piece_dir: Path | None = None,
) -> dict[str, Any]:
    """The STEP, DXF or PDF carries the verification; the views must parse."""
    checks = {
        ".step": lambda: _verify_step(params, path),
        ".dxf": lambda: _verify_dxf(params, path),
        ".pdf": lambda: sheets.verify_pdf(params, path),
        ".stl": lambda: _verify_stl(path),
        ".glb": lambda: _verify_glb(path),
        ".svg": lambda: _verify_svg(path),
        ".png": lambda: (
            sheets.verify_sheet_png(params, path)
            if capability == "cad.sheets"
            else _verify_png(path)
        ),
        ".obj": lambda: extrude_check.verify_obj(params, path, piece_dir),
        ".mtl": lambda: extrude_check.verify_mtl(params, path),
        ".json": lambda: extrude_check.verify_extrude_json(params, path),
    }
    check = checks.get(path.suffix.lower())
    if check is None:
        return _verdict(
            path.name, False, {"error": f"unknown file type {path.suffix}"}, "cad-derived"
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


def _verify_step(params: Mapping[str, Any], path: Path) -> dict[str, Any]:
    """Re-import the STEP: valid, expected solid count, volume and bbox."""
    try:
        shape = occlab.import_step(path)
        measured = occlab.measure(shape)
    except Exception as exc:  # catch-all: an unreadable STEP is a failed verdict
        return _verdict(path.name, False, {"error": str(exc)}, "cadquery")
    expected_solids = int(params.get("expect-solids", 1))
    found_solids = int(measured["solids"])
    ok_count = found_solids == expected_solids
    passed = bool(shape.isValid()) and ok_count
    metrics = dict(measured)
    metrics["expected_solids"] = expected_solids
    thresholds: dict[str, Any] = {
        "expect_solids": expected_solids,
        "volume_rel_tol": None,
        "bbox_abs_tol_mm": None,
    }
    if not ok_count:
        metrics["error"] = f"expected {expected_solids} solid(s), found {found_solids}"
    expect_volume = params.get("expect-volume-mm3")
    if expect_volume is not None:
        wanted_volume = float(expect_volume)
        if wanted_volume <= 0:
            problem = "expect-volume-mm3 must be positive"
            return _verdict(path.name, False, {**metrics, "error": problem}, "cadquery", thresholds)
        tolerance = float(params.get("volume-rel-tol", 0.001))
        difference = abs(float(measured["volume_mm3"]) - wanted_volume) / wanted_volume
        metrics["volume_diff_rel"] = round(difference, 6)
        thresholds["volume_rel_tol"] = tolerance
        passed = passed and difference <= tolerance
    expect_bbox = params.get("expect-bbox-mm")
    if expect_bbox is not None:
        wanted = _expected_bbox(expect_bbox)
        if wanted is None:
            problem = "expect-bbox-mm must be one {x, y, z} item"
            return _verdict(path.name, False, {**metrics, "error": problem}, "cadquery", thresholds)
        tolerance = float(params.get("bbox-abs-tol-mm", 0.01))
        differences = [
            abs(float(side) - want) for side, want in zip(measured["bbox_mm"], wanted, strict=True)
        ]
        metrics["bbox_diff_mm"] = [round(difference, 6) for difference in differences]
        thresholds["bbox_abs_tol_mm"] = tolerance
        passed = passed and all(difference <= tolerance for difference in differences)
    return _verdict(path.name, passed, metrics, "cadquery", thresholds)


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


def _verify_dxf(params: Mapping[str, Any], path: Path) -> dict[str, Any]:
    """Audit the DXF: zero errors, zero fixes, expected layers and units."""
    try:
        document = occlab.read_dxf(path)
        undefined = occlab.dxf_undefined_refs(document)
        audit = occlab.audit_dxf(document)
        defined = occlab.layer_names(document)
    except Exception as exc:  # catch-all: an unreadable DXF is a failed verdict
        return _verdict(path.name, False, {"error": str(exc)}, "ezdxf")
    expected_layers = [str(item["layer"]) for item in params.get("expect-layers") or []]
    missing_layers = [layer for layer in expected_layers if layer not in defined]
    insunits = int(document.header.get("$INSUNITS", 0) or 0)
    measurement = int(document.header.get("$MEASUREMENT", 0) or 0)
    units_ok, units_expected = _check_dxf_units(params.get("units"), insunits, measurement)
    undefined_any = any(undefined[kind] for kind in ("layers", "linetypes", "styles"))
    metrics: dict[str, Any] = {
        "entities": int(occlab.dxf_data(document, audit)["entities"]),
        "layers": len(defined),
        "errors": audit["errors"],
        "fixes": audit["fixes"],
        "missing_layers": missing_layers,
        "undefined_refs": undefined,
        "units_found": [insunits, measurement],
        "units_expected": units_expected,
    }
    thresholds: dict[str, Any] = {
        "audit_errors_max": 0,
        "audit_fixes_max": 0,
        "expect_layers": expected_layers,
        "units": params.get("units"),
    }
    passed = (
        audit["errors"] == 0
        and audit["fixes"] == 0
        and not missing_layers
        and units_ok
        and not undefined_any
    )
    problems = []
    if undefined_any:
        names = []
        for kind in ("layers", "linetypes", "styles"):
            for name in undefined[kind]:
                names.append(f"{kind[:-1]} {name}")
        problems.append("undefined " + ", ".join(names))
    if not units_ok:
        problems.append(f"units found ({insunits},{measurement}) expected {units_expected}")
    if problems:
        metrics["error"] = "; ".join(problems)
    return _verdict(path.name, passed, metrics, "ezdxf", thresholds)


def _check_dxf_units(expected: Any, insunits: int, measurement: int) -> tuple[bool, Any]:
    """Whether the DXF header units match the expectation."""
    if expected is not None:
        wanted = UNIT_CODES[str(expected)]
        return (insunits, measurement) == wanted, list(wanted)
    if insunits == 0:
        return False, "set"
    metric_ok = insunits not in IMPERIAL and measurement == 1
    imperial_ok = insunits in IMPERIAL and measurement == 0
    return metric_ok or imperial_ok, "consistent"


#: The first four bytes of every binary glTF file.
GLB_MAGIC = b"glTF"

#: DXF header codes for each named unit: ($INSUNITS, $MEASUREMENT).
UNIT_CODES = {"mm": (4, 1), "cm": (5, 1), "m": (6, 1), "in": (1, 0), "ft": (2, 0)}
#: $INSUNITS values whose measurement is imperial, per ezdxf's split.
IMPERIAL = {1, 2, 3, 8, 9, 10}


def _verify_glb(path: Path) -> dict[str, Any]:
    """A glb passes when it exists, is non-empty and starts with the glTF magic."""
    try:
        head = path.read_bytes()[:4]
    except OSError as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "cad-derived")
    return _verdict(path.name, head == GLB_MAGIC, {"bytes": path.stat().st_size}, "cad-derived")


def _verify_stl(path: Path) -> dict[str, Any]:
    """An STL passes when it meshes to at least one triangle."""
    try:
        triangles = occlab.stl_triangles(path)
    except OSError as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "cad-derived")
    return _verdict(path.name, triangles > 0, {"triangles": triangles}, "cad-derived")


def _verify_svg(path: Path) -> dict[str, Any]:
    """An SVG view passes when it parses as XML with an <svg> root."""
    try:
        ok = occlab.svg_ok(path)
    except (OSError, ET.ParseError) as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "cad-derived")
    return _verdict(path.name, ok, {"bytes": path.stat().st_size}, "cad-derived")


def _verify_png(path: Path) -> dict[str, Any]:
    """A PNG view passes when matplotlib's image reader opens it."""
    try:
        ok = occlab.png_ok(path)
    except (OSError, ValueError) as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "cad-derived")
    return _verdict(path.name, ok, {"bytes": path.stat().st_size}, "cad-derived")


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    entries = []
    for path in req.assets:
        suffix = path.suffix.lower()
        if suffix == ".step":
            data, images = _preview_step(req, path)
        elif suffix == ".dxf":
            data, images = _preview_dxf(req, path)
        elif suffix == ".pdf":
            data, images = sheets.preview_pdf(path)
        elif suffix == ".obj":
            data, images = extrude_check.preview_obj(req, path)
        elif suffix == ".png" and req.capability == "cad.sheets":
            data, images = sheets.preview_png(path)
        else:
            raise ValueError(
                f"{path.name}: preview the STEP (.step), DXF (.dxf) or PDF (.pdf), not this"
            )
        preview_name = f"{path.name}.preview.json"
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
        entries.append({"file": path.name, "preview": preview_name, "images": images})
    return {"assets": entries}


def _preview_step(req: Request, path: Path) -> tuple[dict[str, Any], list[str]]:
    """The solid's data plus a shaded isometric view of the STEP."""
    shape = occlab.import_step(path)
    measured = occlab.measure(shape)
    view_name = f"{path.stem}.view.png"
    occlab.view_png(shape, req.out_dir / view_name)
    fields: dict[str, Any] = {"valid": bool(shape.isValid())}
    fields.update({key: measured[key] for key in (*SOLID_PROPERTIES, "holes")})
    data = {
        "preview": 1,
        "kind": "cad",
        "summary": _solid_summary(path.stem, fields),
        "solid": fields,
        "views": [{"file": view_name, "label": "shaded isometric view"}],
    }
    return data, [view_name]


def _solid_summary(name: str, fields: Mapping[str, Any]) -> str:
    """``bracket · valid · 20 806 mm³ · 2 holes Ø6.5``."""
    volume = f"{float(fields['volume_mm3']):,.0f}".replace(",", " ")
    parts = [name, "valid" if fields["valid"] else "invalid", f"{volume} mm³"]
    holes = fields["holes"]
    if holes:
        diameters = "/".join(
            sorted({f"{float(hole['diameter_mm']):g}" for hole in holes}, key=float)
        )
        suffix = "s" if len(holes) > 1 else ""
        parts.append(f"{len(holes)} hole{suffix} Ø{diameters}")
    return " · ".join(parts)


def _preview_dxf(req: Request, path: Path) -> tuple[dict[str, Any], list[str]]:
    """The drawing's data plus its PNG view, rendered beside it when missing."""
    document = occlab.read_dxf(path)
    drawing = occlab.dxf_data(document, occlab.audit_dxf(document))
    view_name = f"{path.stem}.png"
    view = req.out_dir / view_name
    if not view.is_file():
        occlab.render_dxf_png(document, view)
    data = {
        "preview": 1,
        "kind": "cad",
        "summary": _drawing_summary(path.stem, drawing),
        "drawing": drawing,
        "views": [{"file": view_name, "label": "plan view"}],
    }
    return data, [view_name]


def _drawing_summary(name: str, drawing: Mapping[str, Any]) -> str:
    """``floor-plan · 27 entities · 5 layers · audit clean``."""
    audit = drawing["audit"]
    verdict = (
        "audit clean"
        if not audit["errors"] and not audit["fixes"]
        else f"audit {audit['errors']} errors {audit['fixes']} fixes"
    )
    return f"{name} · {drawing['entities']} entities · {len(drawing['layers'])} layers · {verdict}"


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [
        _doctor_cadquery(),
        _doctor_ezdxf(),
        _doctor_matplotlib(),
        _doctor_pypdf(),
        _doctor_shapely(),
        _doctor_earcut(),
    ]
    if req.depth == "full":
        checks += [_doctor_step(), _doctor_dxf()]
    return {"checks": checks}


def _doctor_verdict(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """One doctor check; every failure names what fixes the environment."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _fix_for(exc: BaseException) -> str:
    """A missing shared object names the host hint; anything else, a re-pull."""
    message = str(exc)
    if ".so" in message or "shared object" in message:
        return _host_hint()
    return "facet pull cad"


def _doctor_cadquery() -> dict[str, Any]:
    """CadQuery and its OCP kernel import, with versions."""
    try:
        cadquery = importlib.import_module("cadquery")
        importlib.import_module("OCP")
    except Exception as exc:  # catch-all: one broken import must not hide the rest
        return _doctor_verdict("cadquery", False, str(exc), _fix_for(exc))
    return _doctor_verdict(
        "cadquery", True, f"cadquery {getattr(cadquery, '__version__', 'unknown')} and OCP import"
    )


def _doctor_ezdxf() -> dict[str, Any]:
    """ezdxf imports, with its version."""
    try:
        ezdxf = importlib.import_module("ezdxf")
    except Exception as exc:  # catch-all: the check reports, the verb survives
        return _doctor_verdict("ezdxf", False, str(exc), _fix_for(exc))
    return _doctor_verdict("ezdxf", True, f"ezdxf {ezdxf.__version__} imports")


def _doctor_matplotlib() -> dict[str, Any]:
    """matplotlib imports with the Agg backend."""
    try:
        matplotlib = importlib.import_module("matplotlib")
        matplotlib.use("Agg", force=True)
        importlib.import_module("matplotlib.pyplot")
    except Exception as exc:  # catch-all: the check reports, the verb survives
        return _doctor_verdict("matplotlib", False, str(exc), _fix_for(exc))
    return _doctor_verdict("matplotlib", True, f"matplotlib {matplotlib.__version__} with Agg")


def _doctor_pypdf() -> dict[str, Any]:
    """pypdf imports, with its version."""
    try:
        pypdf = importlib.import_module("pypdf")
    except Exception as exc:  # catch-all: the check reports, the verb survives
        return _doctor_verdict("pypdf", False, str(exc), _fix_for(exc))
    return _doctor_verdict("pypdf", True, f"pypdf {pypdf.__version__} imports")


def _doctor_shapely() -> dict[str, Any]:
    """shapely imports, with its version."""
    try:
        shapely = importlib.import_module("shapely")
    except Exception as exc:  # catch-all: the check reports, the verb survives
        return _doctor_verdict("shapely", False, str(exc), _fix_for(exc))
    return _doctor_verdict("shapely", True, f"shapely {shapely.__version__} imports")


def _doctor_earcut() -> dict[str, Any]:
    """mapbox_earcut imports for triangulation."""
    try:
        earcut = importlib.import_module("mapbox_earcut")
    except Exception as exc:  # catch-all: the check reports, the verb survives
        return _doctor_verdict("mapbox-earcut", False, str(exc), _fix_for(exc))
    version = getattr(earcut, "__version__", "unknown")
    return _doctor_verdict("mapbox-earcut", True, f"mapbox-earcut {version} imports")


def _doctor_step() -> dict[str, Any]:
    """Full depth: a 10 mm box exports to STEP and reads back with one solid."""
    cadquery = importlib.import_module("cadquery")
    try:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "doctor.step"
            occlab.export_step(cadquery.Workplane().box(10, 10, 10), path)
            shape = occlab.import_step(path)
            valid = bool(shape.isValid())
            solids = len(shape.Solids())
    except Exception as exc:  # catch-all: the check reports, the verb survives
        return _doctor_verdict("step", False, f"STEP roundtrip failed: {exc}", "facet pull cad")
    detail = "a 10 mm box exports to STEP and reads back valid with one solid"
    if valid and solids == 1:
        return _doctor_verdict("step", True, detail)
    return _doctor_verdict("step", False, f"{detail}: got valid={valid} solids={solids}")


def _doctor_dxf() -> dict[str, Any]:
    """Full depth: a single line exports to DXF and reads back audited clean."""
    ezdxf = importlib.import_module("ezdxf")
    try:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "doctor.dxf"
            document = ezdxf.new("R2018")
            document.modelspace().add_line((0, 0), (10, 0))
            document.saveas(path)
            reloaded = occlab.read_dxf(path)
            audit = occlab.audit_dxf(reloaded)
            entities = len(reloaded.modelspace())
            ok = entities == 1 and audit == {"errors": 0, "fixes": 0}
    except Exception as exc:  # catch-all: the check reports, the verb survives
        return _doctor_verdict("dxf", False, f"DXF roundtrip failed: {exc}", "facet pull cad")
    audit_line = f"audit {audit['errors']}/{audit['fixes']}"
    detail = f"a line exports to DXF and reads back: {entities} entity, {audit_line}"
    return _doctor_verdict("dxf", ok, detail)


runner.main()
