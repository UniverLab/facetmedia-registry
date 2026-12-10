"""Verification and preview for ``cad.extrude`` OBJ/MTL/JSON outputs."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import extrude
import extrude_mesh
import extrude_region
import occlab
import sheets
from shapely.ops import unary_union

OBJ_VERTEX_PARTS = 4
OBJ_USEMTL_PARTS = 2
OBJ_FACE_PARTS = 4
OBJ_FACE_TOKENS = 3
EDGE_PAIR_COUNT = 2
SIGNED_VOLUME_DENOMINATOR = 6.0
VOLUME_REL_TOL = extrude.VOLUME_REL_TOL
AREA_EPS = extrude.AREA_EPS


def _parse_obj(
    path: Path,
) -> tuple[list[tuple[float, float, float]], dict[str, list[tuple[int, int, int]]]]:
    """OBJ vertices and ``usemtl``-grouped triangle faces."""
    vertices: list[tuple[float, float, float]] = []
    layers: dict[str, list[tuple[int, int, int]]] = {}
    current = ""
    for raw in path.read_text(encoding="utf-8").splitlines():
        parts = raw.split()
        if not parts:
            continue
        if parts[0] == "v" and len(parts) >= OBJ_VERTEX_PARTS:
            vertices.append((float(parts[1]), float(parts[2]), float(parts[3])))
        elif parts[0] == "usemtl" and len(parts) >= OBJ_USEMTL_PARTS:
            current = parts[1]
            layers.setdefault(current, [])
        elif parts[0] == "f" and len(parts) >= OBJ_FACE_PARTS:
            face = tuple(_face_index(token, len(vertices)) for token in parts[1:OBJ_FACE_PARTS])
            if current:
                layers[current].append(face)
    return vertices, layers


def _face_index(token: str, count: int) -> int:
    """A 0-based vertex index from an OBJ face token."""
    index = int(token.split("/", 1)[0])
    return index - 1 if index > 0 else count + index


def _mesh_metrics(
    vertices: Sequence[tuple[float, float, float]], faces: Sequence[tuple[int, int, int]]
) -> dict[str, Any]:
    """Closedness, degeneracy and signed volume of one layer's faces."""
    edges: dict[tuple[int, int], int] = {}
    volume = 0.0
    degenerate = 0
    for face in faces:
        points = [vertices[index] for index in face]
        if extrude_mesh.triangle_area(*points) <= AREA_EPS:
            degenerate += 1
        for index in range(OBJ_FACE_TOKENS):
            a, b = face[index], face[(index + 1) % OBJ_FACE_TOKENS]
            key = (min(a, b), max(a, b))
            edges[key] = edges.get(key, 0) + 1
        a, b, c = points
        volume += (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        ) / SIGNED_VOLUME_DENOMINATOR
    bad_edges = sum(1 for count in edges.values() if count != EDGE_PAIR_COUNT)
    return {
        "faces": len(faces),
        "edges": len(edges),
        "open_edges": bad_edges,
        "degenerate_faces": degenerate,
        "volume_m3": round(volume, 9),
        "closed": bad_edges == 0 and degenerate == 0,
    }


def _expected_simple_metrics(
    params: Mapping[str, Any], piece_dir: Path | None
) -> dict[str, tuple[float, float]]:
    """``layer -> (area_m2, height_m)`` for layers not affected by windows/openings."""
    dxf_raw = params.get("dxf")
    if not isinstance(dxf_raw, str) or not dxf_raw.strip():
        raise ValueError("dxf: required to verify layer volume")
    path = Path(dxf_raw)
    if not path.is_absolute() and piece_dir is not None:
        path = piece_dir / path
    if not path.is_file():
        raise ValueError(f"dxf: {path} is unavailable for volume verification")
    doc = occlab.read_dxf(path)
    metres = sheets.drawing_mm_per_unit(doc) / 1000.0
    levels = extrude._levels(params.get("levels"))
    opening_specs = extrude._openings(params.get("openings"))
    layer_names = [level.layer for level in levels] + [item.layer for item in opening_specs]
    found = extrude_region.extract_polygons(doc, layer_names, metres)
    openings, _warnings = extrude._opening_geometry(found, opening_specs)
    metrics: dict[str, tuple[float, float]] = {}
    for fold, record in found.items():
        layer_levels = [item for item in levels if item.fold == fold]
        if not layer_levels or any(item.window is not None for item in layer_levels):
            continue
        level = layer_levels[0]
        parts = extrude_region.build_layer_region(record["polygons"])
        region = unary_union(parts) if parts else None
        is_cut = region is not None and any(
            extrude._overlaps_area(opening.geometry, region)
            and opening.spec.sill < level.z1
            and opening.spec.head > level.z0
            for opening in openings
        )
        if is_cut:
            continue
        metrics[fold] = (sum(float(part.area) for part in parts), level.z1 - level.z0)
    return metrics


def verify_obj(
    params: Mapping[str, Any], path: Path, piece_dir: Path | None = None
) -> dict[str, Any]:
    """Re-read an extrude OBJ: closed layers, no degenerate faces, volume."""
    try:
        vertices, layers = _parse_obj(path)
    except Exception as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "cad-extrude")
    try:
        expected = _expected_simple_metrics(params, piece_dir)
    except Exception as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "cad-extrude")
    metrics: dict[str, Any] = {"layers": {}}
    passed = bool(layers)
    for layer, faces in layers.items():
        layer_metrics = _mesh_metrics(vertices, faces)
        fold = layer.casefold()
        if fold in expected:
            area, height = expected[fold]
            wanted = area * height
            difference = abs(layer_metrics["volume_m3"] - wanted)
            layer_metrics["expected_volume_m3"] = round(wanted, 9)
            layer_metrics["volume_diff_rel"] = round(difference / wanted, 9) if wanted else 0.0
            layer_metrics["closed"] = bool(
                layer_metrics["closed"] and difference <= wanted * VOLUME_REL_TOL
            )
        metrics["layers"][layer] = layer_metrics
        passed = passed and bool(layer_metrics["closed"])
    if not layers:
        metrics["error"] = "no usemtl layers found"
    return _verdict(path.name, passed, metrics, "cad-extrude", {"volume_rel_tol": VOLUME_REL_TOL})


def verify_mtl(params: Mapping[str, Any], path: Path) -> dict[str, Any]:
    """The MTL names exactly the materials the sibling OBJ uses."""
    obj_path = path.with_suffix(".obj")
    try:
        _vertices, obj_layers = _parse_obj(obj_path)
        materials = {
            line.split(None, 1)[1]
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.startswith("newmtl ")
        }
    except Exception as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "cad-extrude")
    wanted = set(obj_layers)
    ok = materials == wanted
    metrics = {"materials": sorted(materials), "expected": sorted(wanted)}
    if not ok:
        metrics["error"] = "mtl materials differ from obj usemtl layers"
    return _verdict(path.name, ok, metrics, "cad-extrude")


def verify_extrude_json(params: Mapping[str, Any], path: Path) -> dict[str, Any]:
    """The extrude JSON has metre facts whose totals match its layers."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return _verdict(path.name, False, {"error": str(exc)}, "cad-extrude")
    layers = data.get("layers") if isinstance(data, dict) else None
    ok = (
        isinstance(data, dict)
        and data.get("units") == "m"
        and isinstance(layers, list)
        and all(isinstance(layer, dict) for layer in layers)
    )
    metrics: dict[str, Any] = {"layers": len(layers) if isinstance(layers, list) else 0}
    if ok:
        volume = sum(float(layer.get("volume_m3", 0.0)) for layer in layers)
        ok = abs(volume - float(data.get("total_volume_m3", -1.0))) <= max(1e-6, abs(volume) * 1e-6)
        metrics["total_volume_m3"] = data.get("total_volume_m3")
        metrics["computed_volume_m3"] = round(volume, 9)
    if not ok:
        metrics["error"] = "extrude json facts are incomplete or inconsistent"
    return _verdict(path.name, ok, metrics, "cad-extrude")


def _verdict(
    file: str, passed: bool, metrics: dict[str, Any], verifier: str, thresholds: Any = None
) -> dict[str, Any]:
    """One asset verdict in the runner's shape."""
    return {
        "file": file,
        "passed": passed,
        "metrics": metrics,
        "thresholds": thresholds or {},
        "verifier": verifier,
    }


def preview_obj(req: Any, path: Path) -> tuple[dict[str, Any], list[str]]:
    """CAD preview for an extrude OBJ: the JSON facts plus the shaded view."""
    json_path = path.with_suffix(".json")
    view_name = f"{path.stem}.view.png"
    facts: dict[str, Any] = {}
    if json_path.is_file():
        facts = json.loads(json_path.read_text(encoding="utf-8"))
    layers = facts.get("layers", [])
    volume = float(facts.get("total_volume_m3", 0.0))
    summary = (
        f"{path.stem} · {len(layers)} layer{'s' if len(layers) != 1 else ''} · {volume:.3f} m³"
    )
    data = {
        "preview": 1,
        "kind": "cad",
        "summary": summary[:160],
        "extrude": facts,
        "views": [{"file": view_name, "label": "shaded isometric view"}],
    }
    return data, [view_name]
