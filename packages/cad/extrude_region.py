"""Layered DXF polygon extraction and even-depth region construction."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from shapely.geometry import Polygon
from shapely.ops import polygonize, unary_union
from shapely.validation import make_valid

AREA_EPS = 1e-12
MIN_RING_POINTS = 3


def polygon_parts(geometry: Any) -> list[Any]:
    """Every ``Polygon`` inside a Shapely geometry, empty ones dropped."""
    if geometry.is_empty:
        return []
    if geometry.geom_type == "Polygon":
        return [geometry] if geometry.area > AREA_EPS else []
    if hasattr(geometry, "geoms"):
        found: list[Any] = []
        for part in geometry.geoms:
            found.extend(polygon_parts(part))
        return found
    return []


def _polyline_points(entity: Any) -> list[tuple[float, float]] | None:
    """XY points of a closed polyline entity, or ``None`` when it is open."""
    kind = entity.dxftype()
    if kind == "LWPOLYLINE":
        if not bool(entity.closed):
            return None
        return [(float(point[0]), float(point[1])) for point in entity.get_points()]
    if kind == "POLYLINE":
        if not bool(entity.is_closed):
            return None
        return [
            (float(vertex.dxf.location.x), float(vertex.dxf.location.y))
            for vertex in entity.vertices
        ]
    return None


def _valid_polygon(points: Sequence[tuple[float, float]]) -> Any | None:
    """A valid polygon for the points, repairing simple DXF artefacts."""
    polygon = Polygon(points)
    if polygon.is_valid and polygon.area > AREA_EPS:
        return polygon
    fixed = make_valid(polygon)
    parts = polygon_parts(fixed)
    return parts[0] if len(parts) == 1 else None


def extract_polygons(
    doc: Any, layer_names: Sequence[str], metres_per_unit: float
) -> dict[str, dict[str, Any]]:
    """Closed polylines per wanted layer, with ignored entity counts."""
    wanted = {name.casefold(): name for name in layer_names}
    found: dict[str, dict[str, Any]] = {
        fold: {"name": name, "polygons": [], "ignored": 0} for fold, name in wanted.items()
    }
    for entity in doc.modelspace():
        fold = str(entity.dxf.get("layer", "0")).casefold()
        record = found.get(fold)
        if record is None:
            continue
        points = _polyline_points(entity)
        if points is None or len({(round(x, 9), round(y, 9)) for x, y in points}) < MIN_RING_POINTS:
            record["ignored"] += 1
            continue
        metres = [(x * metres_per_unit, y * metres_per_unit) for x, y in points]
        polygon = _valid_polygon(metres)
        if polygon is None:
            record["ignored"] += 1
            continue
        record["polygons"].append(polygon)
    return found


def _union_overlaps(polygons: Sequence[Any]) -> list[Any]:
    """Union pairs that intersect without either containing the other."""
    merged = list(polygons)
    changed = True
    while changed:
        changed = False
        for i, first in enumerate(merged):
            for j in range(i + 1, len(merged)):
                second = merged[j]
                if not first.intersects(second):
                    continue
                if first.covers(second) or second.covers(first):
                    continue
                merged[i] = first.union(second)
                merged.pop(j)
                changed = True
                break
            if changed:
                break
    return merged


def build_layer_region(polygons: Sequence[Any]) -> list[Any]:
    """Union overlaps, then apply even/odd containment depth to layer rings."""
    if not polygons:
        return []
    sources = _union_overlaps(polygons)
    boundaries = unary_union([polygon.boundary for polygon in sources])
    kept = [
        face
        for face in polygonize(boundaries)
        if sum(polygon.covers(face.representative_point()) for polygon in sources) % 2 == 1
    ]
    return polygon_parts(unary_union(kept)) if kept else []
