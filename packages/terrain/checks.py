"""Verification and preview helpers for ``terrain.contours`` and ``terrain.parcel``."""

from __future__ import annotations

import importlib
import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import contours

ELEV_TOL = 1e-6
METRIC_TOL = 1e-2
MIN_PARCEL_SIDES = 3
INSUNITS_METRES = 6
MEASUREMENT_METRIC = 1
OBJ_MIN_TOKENS = 4
CONTOUR_JSON_KEYS = frozenset(
    {
        "centre",
        "utm_zone",
        "offset_m",
        "tiles",
        "access_date",
        "radius_m",
        "interval_m",
        "height_centre_m",
        "height_min_m",
        "height_max_m",
        "relief_m",
        "mean_slope_pct",
        "max_slope_pct",
        "attribution",
        "warnings",
        "grid_shape",
        "vertex_count",
    }
)


def _verdict(file: str, passed: bool, metrics: dict[str, Any], verifier: str) -> dict[str, Any]:
    return {
        "file": file,
        "passed": passed,
        "metrics": metrics,
        "thresholds": {},
        "verifier": verifier,
    }


def _audit_dxf(path: Path) -> tuple[Any, dict[str, int], set[str]]:
    ezdxf = importlib.import_module("ezdxf")
    doc = ezdxf.readfile(str(path))
    audit = doc.audit()
    layers = {layer.dxf.name for layer in doc.layers}
    return doc, {"errors": len(audit.errors), "fixes": len(audit.fixes)}, layers


def _is_multiple(value: float, step: float) -> bool:
    if step <= 0:
        return False
    ratio = value / step
    return abs(ratio - round(ratio)) <= ELEV_TOL


def _verify_contours_dxf(params: Mapping[str, Any], path: Path) -> dict[str, Any]:
    try:
        doc, audit, layers = _audit_dxf(path)
    except Exception as exc:  # catch-all: unreadable DXF fails verification
        return _verdict(path.name, False, {"error": str(exc)}, "terrain-contours")
    missing = [name for name in contours.REQUIRED_LAYERS if name not in layers]
    interval_m = float(params.get("interval-m", 1.0))
    index_every = int(params.get("index-every", 5))
    bad_elevs: list[float] = []
    contour_count = 0
    for entity in doc.modelspace():
        layer = entity.dxf.get("layer", "0")
        if entity.dxftype() != "LWPOLYLINE" or layer not in ("C-TOPO-CURVAS", "C-TOPO-MAESTRAS"):
            continue
        contour_count += 1
        elev = float(entity.dxf.get("elevation", 0.0))
        step = interval_m * index_every if layer == "C-TOPO-MAESTRAS" else interval_m
        if not _is_multiple(elev, step):
            bad_elevs.append(elev)
    insunits = int(doc.header.get("$INSUNITS", 0) or 0)
    measurement = int(doc.header.get("$MEASUREMENT", 0) or 0)
    passed = (
        audit["errors"] == 0
        and audit["fixes"] == 0
        and not missing
        and not bad_elevs
        and insunits == INSUNITS_METRES
        and measurement == MEASUREMENT_METRIC
    )
    metrics: dict[str, Any] = {
        "audit": audit,
        "missing_layers": missing,
        "contours": contour_count,
        "bad_elevations": bad_elevs,
        "units": [insunits, measurement],
    }
    return _verdict(path.name, passed, metrics, "terrain-contours")


def _parse_obj(path: Path) -> tuple[int, list[tuple[int, int, int]]]:
    vertices = 0
    faces: list[tuple[int, int, int]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        parts = raw.split()
        if not parts:
            continue
        if parts[0] == "v" and len(parts) >= OBJ_MIN_TOKENS:
            _ = float(parts[1]), float(parts[2]), float(parts[3])
            vertices += 1
        elif parts[0] == "f" and len(parts) >= OBJ_MIN_TOKENS:
            idx = tuple(int(tok.split("/", 1)[0]) for tok in parts[1:OBJ_MIN_TOKENS])
            faces.append((idx[0], idx[1], idx[2]))
    return vertices, faces


def _verify_contours_obj(path: Path) -> dict[str, Any]:
    json_path = path.with_suffix(".json")
    try:
        vertices, faces = _parse_obj(path)
        meta = json.loads(json_path.read_text(encoding="utf-8"))
        ny, nx = int(meta["grid_shape"][0]), int(meta["grid_shape"][1])
    except Exception as exc:  # catch-all: missing/malformed OBJ or JSON fails verify
        return _verdict(path.name, False, {"error": str(exc)}, "terrain-contours")
    expected_v = ny * nx
    expected_f = 2 * max(0, ny - 1) * max(0, nx - 1)
    indices_ok = all(1 <= idx <= vertices for face in faces for idx in face)
    passed = (
        vertices == expected_v
        and vertices == int(meta.get("vertex_count", -1))
        and len(faces) == expected_f
        and indices_ok
    )
    metrics = {
        "vertices": vertices,
        "expected_vertices": expected_v,
        "faces": len(faces),
        "expected_faces": expected_f,
    }
    return _verdict(path.name, passed, metrics, "terrain-contours")


def _verify_contours_json(params: Mapping[str, Any], path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "terrain-contours")
    missing = sorted(CONTOUR_JSON_KEYS - set(data)) if isinstance(data, dict) else ["not-object"]
    if missing:
        return _verdict(path.name, False, {"missing_keys": missing}, "terrain-contours")
    relief_ok = math.isclose(
        float(data["relief_m"]),
        float(data["height_max_m"]) - float(data["height_min_m"]),
        abs_tol=METRIC_TOL,
    )
    expected_interval = float(params.get("interval-m", data["interval_m"]))
    interval_ok = math.isclose(float(data["interval_m"]), expected_interval, abs_tol=ELEV_TOL)
    warnings = data.get("warnings")
    warnings_ok = isinstance(warnings, list) and len(warnings) >= 1
    obj_ok = True
    obj_path = path.with_suffix(".obj")
    if obj_path.is_file():
        v_count, _faces = _parse_obj(obj_path)
        obj_ok = v_count == int(data["vertex_count"])
    passed = (
        data.get("attribution") == contours.ATTRIBUTION
        and relief_ok
        and interval_ok
        and warnings_ok
        and obj_ok
    )
    metrics = {
        "relief_m": data["relief_m"],
        "vertex_count": data["vertex_count"],
        "obj_match": obj_ok,
    }
    return _verdict(path.name, passed, metrics, "terrain-contours")


def _parcel_poly_metrics(doc: Any) -> tuple[float, float, int, int]:
    shapely_geom = importlib.import_module("shapely.geometry")
    polys = []
    texts = 0
    for entity in doc.modelspace():
        if entity.dxf.get("layer") != "C-LOTE":
            continue
        if entity.dxftype() == "LWPOLYLINE" and entity.closed:
            polys.append(list(entity.get_points("xy")))
        elif entity.dxftype() == "TEXT":
            texts += 1
    if not polys:
        return 0.0, 0.0, 0, texts
    pts = polys[0]
    poly = shapely_geom.Polygon(pts)
    return float(poly.area), float(poly.length), len(pts), texts


def _verify_parcel_dxf(path: Path) -> dict[str, Any]:
    try:
        doc, audit, layers = _audit_dxf(path)
        area, perim, n_pts, n_texts = _parcel_poly_metrics(doc)
    except Exception as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "terrain-parcel")
    insunits = int(doc.header.get("$INSUNITS", 0) or 0)
    measurement = int(doc.header.get("$MEASUREMENT", 0) or 0)
    json_ok = True
    json_path = path.with_suffix(".json")
    if json_path.is_file():
        meta = json.loads(json_path.read_text(encoding="utf-8"))
        json_ok = math.isclose(area, float(meta["area_m2"]), abs_tol=0.1) and math.isclose(
            perim, float(meta["perimeter_m"]), abs_tol=0.1
        )
    passed = (
        audit["errors"] == 0
        and audit["fixes"] == 0
        and "C-LOTE" in layers
        and n_pts >= MIN_PARCEL_SIDES
        and n_texts == n_pts
        and area > 0
        and insunits == INSUNITS_METRES
        and measurement == MEASUREMENT_METRIC
        and json_ok
    )
    metrics = {"audit": audit, "area_m2": round(area, 4), "perimeter_m": round(perim, 4)}
    return _verdict(path.name, passed, metrics, "terrain-parcel")


def _verify_parcel_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        area = float(data["area_m2"])
        perim = float(data["perimeter_m"])
        sides = [float(s) for s in data["sides_m"]]
        origin = data["origin"]
        utm_zone = str(data["utm_zone"])
    except Exception as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "terrain-parcel")
    dxf_ok = True
    dxf_path = path.with_suffix(".dxf")
    if dxf_path.is_file():
        doc, _audit, _layers = _audit_dxf(dxf_path)
        d_area, d_perim, _n_pts, _n_texts = _parcel_poly_metrics(doc)
        dxf_ok = math.isclose(area, d_area, abs_tol=0.1) and math.isclose(
            perim, d_perim, abs_tol=0.1
        )
    passed = (
        area > 0
        and perim > 0
        and len(sides) >= MIN_PARCEL_SIDES
        and math.isclose(sum(sides), perim, abs_tol=METRIC_TOL)
        and isinstance(origin, Mapping)
        and "lat" in origin
        and "lon" in origin
        and bool(utm_zone)
        and dxf_ok
    )
    return _verdict(path.name, passed, {"area_m2": area, "perimeter_m": perim}, "terrain-parcel")


def verify_asset(params: Mapping[str, Any], path: Path, capability: str) -> dict[str, Any]:
    """Verify one output asset of ``terrain.contours`` or ``terrain.parcel``."""
    suffix = path.suffix.lower()
    if capability == "terrain.parcel":
        if suffix == ".dxf":
            return _verify_parcel_dxf(path)
        if suffix == ".json":
            return _verify_parcel_json(path)
    else:
        if suffix == ".dxf":
            return _verify_contours_dxf(params, path)
        if suffix == ".obj":
            return _verify_contours_obj(path)
        if suffix == ".json":
            return _verify_contours_json(params, path)
    return _verdict(path.name, False, {"error": f"unexpected file {path.name}"}, "terrain")


def preview_asset(out_dir: Path, path: Path) -> tuple[dict[str, Any], list[str]]:
    """Build preview JSON payload and rendered view names for a terrain asset."""
    suffix = path.suffix.lower()
    if suffix == ".dxf":
        ezdxf = importlib.import_module("ezdxf")
        cfg = importlib.import_module("ezdxf.addons.drawing.config")
        draw_mpl = importlib.import_module("ezdxf.addons.drawing.matplotlib")
        doc = ezdxf.readfile(str(path))
        audit = doc.audit()
        counts: dict[str, int] = {}
        for entity in doc.modelspace():
            layer = entity.dxf.layer
            counts[layer] = counts.get(layer, 0) + 1
        view_name = f"{path.stem}.png"
        conf = cfg.Configuration(
            background_policy=cfg.BackgroundPolicy.WHITE, color_policy=cfg.ColorPolicy.COLOR
        )
        draw_mpl.qsave(
            doc.modelspace(), str(out_dir / view_name), bg="#FFFFFF", dpi=150, config=conf
        )
        data = {
            "preview": 1,
            "kind": "cad",
            "summary": f"{path.stem} · {len(doc.modelspace())} entities · {len(counts)} layers"[
                :160
            ],
            "drawing": {
                "units": "m",
                "entities": len(doc.modelspace()),
                "layers": [{"name": k, "entities": counts[k]} for k in sorted(counts)],
                "audit": {"errors": len(audit.errors), "fixes": len(audit.fixes)},
            },
            "views": [{"file": view_name, "label": "plan view"}],
        }
        return data, [view_name]
    data = {
        "preview": 1,
        "kind": "text",
        "summary": path.name,
        "fields": {"bytes": path.stat().st_size},
    }
    return data, []
