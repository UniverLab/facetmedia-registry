"""The terrain package runner: Copernicus DEM contours/mesh and UTM parcels."""

from __future__ import annotations

import importlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import checks
import contours
import parcel
from facet_runner_sdk import Request, Runner

runner = Runner()

DOCTOR_IMPORTS = (
    ("ezdxf", "ezdxf"),
    ("numpy", "numpy"),
    ("matplotlib", "matplotlib"),
    ("contourpy", "contourpy"),
    ("rasterio", "rasterio"),
    ("pyproj", "pyproj"),
    ("shapely", "shapely"),
)


def _archdraw() -> Any:
    """Import archdraw from facet_lib when pulled, or repo lib/ in tests."""
    try:
        return importlib.import_module("facet_lib.archdraw")
    except ImportError:
        lib_dir = Path(__file__).resolve().parents[2] / "lib"
        if str(lib_dir) not in sys.path:
            sys.path.insert(0, str(lib_dir))
        return importlib.import_module("archdraw")


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    archdraw = _archdraw()
    if req.capability == "terrain.contours":
        return contours.run_contours(params, req.out_dir, req.piece_dir, archdraw)
    if req.capability == "terrain.parcel":
        return parcel.run_parcel(params, req.out_dir, req.piece_dir, archdraw)
    raise ValueError(f"unknown capability: {req.capability}")


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    return {"assets": [checks.verify_asset(params, path, req.capability) for path in req.assets]}


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    entries = []
    for path in req.assets:
        data, images = checks.preview_asset(req.out_dir, path)
        preview_name = f"{path.name}.preview.json"
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
        entries.append({"file": path.name, "preview": preview_name, "images": images})
    return {"assets": entries}


def _check_import(mod_name: str, dist_name: str) -> dict[str, Any]:
    try:
        mod = importlib.import_module(mod_name)
    except Exception as exc:  # catch-all: doctor reports every import failure
        return {"name": dist_name, "ok": False, "detail": str(exc), "fix": "facet pull terrain"}
    ver = getattr(mod, "__version__", "unknown")
    return {"name": dist_name, "ok": True, "detail": f"{dist_name} {ver} imports", "fix": ""}


def _check_archdraw() -> dict[str, Any]:
    try:
        mod = _archdraw()
        _ = len(mod.LAYERS)
    except Exception as exc:  # catch-all: doctor reports failure
        return {"name": "archdraw", "ok": False, "detail": str(exc), "fix": "facet pull terrain"}
    return {"name": "archdraw", "ok": True, "detail": "archdraw layers available", "fix": ""}


def _check_full_roundtrip() -> dict[str, Any]:
    try:
        np = importlib.import_module("numpy")
        contourpy = importlib.import_module("contourpy")
        archdraw = _archdraw()
        _zone, fwd, _inv = contours._utm_transformer(6.24, -75.58)
        _ = fwd.transform(-75.58, 6.24)
        xs = np.linspace(-30.0, 30.0, 3)
        ys = np.linspace(-30.0, 30.0, 3)
        xg, yg = np.meshgrid(xs, ys)
        lines = contourpy.contour_generator(x=xg, y=yg, z=xg + yg).lines(0.0)
        with tempfile.TemporaryDirectory() as tmp:
            doc = archdraw.new_drawing()
            out = Path(tmp) / "doctor.dxf"
            doc.saveas(str(out))
            _doc, audit, _layers = checks._audit_dxf(out)
            ok = bool(lines) and audit == {"errors": 0, "fixes": 0}
    except Exception as exc:  # catch-all: doctor reports failure
        return {
            "name": "terrain-roundtrip",
            "ok": False,
            "detail": str(exc),
            "fix": "facet pull terrain",
        }
    return {
        "name": "terrain-roundtrip",
        "ok": ok,
        "detail": "pyproj, contourpy, and archdraw DXF roundtrip clean",
        "fix": "",
    }


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks_list = [_check_import(mod, dist) for mod, dist in DOCTOR_IMPORTS]
    checks_list.append(_check_archdraw())
    if req.depth == "full":
        checks_list.append(_check_full_roundtrip())
    return {"checks": checks_list}


runner.main()
