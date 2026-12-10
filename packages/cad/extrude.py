"""``cad.extrude``: layered DXF plans become closed metre meshes.

Closed wall polylines are read in the drawing's own units and converted to
metres.  A layer's region follows the workshop rule: overlapping rings are
unioned first, then even-odd containment makes partitions inside a wall's
inner ring solid again.  Levels pick polygons by centroid window and
openings cut three-slab wall prisms.  The OBJ is verified by re-reading its
faces, materials and JSON facts.
"""

from __future__ import annotations

import importlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import extrude_output
import extrude_region
import extrude_view
import occlab
import sheets
from extrude_mesh import MeshBuilder, strip_triangles, triangle_area, xy_turn
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
AREA_EPS = 1e-12
EDGE_EPS = 1e-9
HEIGHT_EPS = 1e-9
VOLUME_REL_TOL = 0.001
MIN_RING_POINTS = 3
TRIANGLE_INDICES = 3
WINDOW_SIZE = 4
COLLINEAR_EPS = 1e-11
SPLIT_EPS = 1e-6


@dataclass(frozen=True)
class Level:
    """One validated ``levels`` item with its layer match key."""

    layer: str
    fold: str
    z0: float
    z1: float
    window: tuple[float, float, float, float] | None
    index: int


@dataclass(frozen=True)
class OpeningSpec:
    """One validated ``openings`` item before its polygons are known."""

    layer: str
    fold: str
    sill: float
    head: float
    index: int


@dataclass(frozen=True)
class Opening:
    """An opening spec joined to the closed polylines on its layer."""

    spec: OpeningSpec
    geometry: Any


@dataclass(frozen=True)
class Slab:
    """One z interval of a wall prism and the XY region left in it."""

    z0: float
    z1: float
    geometry: Any


def _number(value: Any, field: str) -> float:
    """A finite JSON number, refusing bools and strings."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{field}: must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{field}: must be finite")
    return number


def _window(value: Any) -> tuple[float, float, float, float] | None:
    """Validate the optional metre window ``[x0, y0, x1, y1]``."""
    if value is None:
        return None
    if not isinstance(value, Sequence) or isinstance(value, str) or len(value) != WINDOW_SIZE:
        raise ValueError("window must be [x0, y0, x1, y1]")
    x0, y0, x1, y1 = (_number(item, "window") for item in value)
    if x1 <= x0 or y1 <= y0:
        raise ValueError("window must have x1 > x0 and y1 > y0")
    return (x0, y0, x1, y1)


def _levels(raw: Any) -> list[Level]:
    """Validate ``levels`` and keep the caller's order for first-match wins."""
    if not isinstance(raw, Sequence) or isinstance(raw, str) or not raw:
        raise ValueError("levels: at least one level is required")
    levels: list[Level] = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise ValueError(f"levels[{index}]: must be an object")
        layer = str(item.get("layer") or "")
        if not layer:
            raise ValueError(f"levels[{index}]: layer is required")
        z0 = _number(item.get("z0"), f"levels[{index}].z0")
        z1 = _number(item.get("z1"), f"levels[{index}].z1")
        if z1 <= z0:
            raise ValueError(f"levels[{index}]: z1 must exceed z0")
        levels.append(Level(layer, layer.casefold(), z0, z1, _window(item.get("window")), index))
    return levels


def _openings(raw: Any) -> list[OpeningSpec]:
    """Validate ``openings``; an absent list is the manifest's empty default."""
    if raw is None:
        return []
    if not isinstance(raw, Sequence) or isinstance(raw, str):
        raise ValueError("openings: must be an array")
    specs: list[OpeningSpec] = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise ValueError(f"openings[{index}]: must be an object")
        layer = str(item.get("layer") or "")
        if not layer:
            raise ValueError(f"openings[{index}]: layer is required")
        sill = _number(item.get("sill"), f"openings[{index}].sill")
        head = _number(item.get("head"), f"openings[{index}].head")
        if head <= sill:
            raise ValueError(f"openings[{index}]: head must exceed sill")
        specs.append(OpeningSpec(layer, layer.casefold(), sill, head, index))
    return specs


def _checked_name(params: Mapping[str, Any]) -> str:
    """Validate the asset base name."""
    name = str(params.get("name") or "")
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"name {name!r} must match {NAME_RE.pattern}")
    return name


def _resolve_dxf(raw: Any, piece_dir: Path) -> Path:
    """Resolve the DXF path relative to ``piece_dir`` when relative."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("dxf: required")
    path = Path(raw)
    resolved = path if path.is_absolute() else (piece_dir / path)
    if not resolved.is_file():
        raise ValueError(f"dxf: {resolved} does not exist")
    return resolved


def _match_level(levels: Sequence[Level], layer_fold: str, point: Any) -> Level | None:
    """First matching window level, falling back to the layer's first default."""
    x, y = float(point.x), float(point.y)
    default = None
    for level in levels:
        if level.fold != layer_fold:
            continue
        if level.window is None:
            if default is None:
                default = level
        elif _inside_window(level.window, x, y):
            return level
    return default


def _inside_window(window: tuple[float, float, float, float], x: float, y: float) -> bool:
    """Inclusive window containment in metres."""
    x0, y0, x1, y1 = window
    return x0 <= x <= x1 and y0 <= y <= y1


def _ignored_warnings(found: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """Receipt warnings for entities the extractor could not use."""
    warnings: list[str] = []
    for record in found.values():
        ignored = int(record["ignored"])
        if ignored:
            warnings.append(
                f"{record['name']}: ignored {ignored} open, non-polyline or degenerate entities"
            )
    return warnings


def _assign_parts(
    regions: Mapping[str, list[Any]], levels: Sequence[Level]
) -> tuple[dict[tuple[str, int], tuple[Level, list[Any]]], list[str]]:
    """Match every region polygon to its first level; unmatched ones warn."""
    assigned: dict[tuple[str, int], tuple[Level, list[Any]]] = {}
    warnings: list[str] = []
    for fold, parts in regions.items():
        layer_levels = [level for level in levels if level.fold == fold]
        unmatched = 0
        for part in parts:
            level = _match_level(layer_levels, fold, part.centroid)
            if level is None:
                unmatched += 1
                continue
            key = (fold, level.index)
            entry = assigned.get(key)
            if entry is None:
                assigned[key] = (level, [part])
            else:
                _level, collected = entry
                collected.append(part)
        if unmatched and layer_levels:
            warnings.append(
                f"{layer_levels[0].layer}: {unmatched} region polygons matched no level"
            )
    return assigned, warnings


def _opening_geometry(
    found: Mapping[str, Mapping[str, Any]], specs: Sequence[OpeningSpec]
) -> tuple[list[Opening], list[str]]:
    """Join opening specs to polygons and warn when a layer has no usable shape."""
    openings: list[Opening] = []
    warnings: list[str] = []
    for spec in specs:
        record = found.get(spec.fold, {"polygons": []})
        polygons = list(record["polygons"])
        if polygons:
            openings.append(Opening(spec, unary_union(polygons)))
        else:
            warnings.append(
                f"opening on {spec.layer} sill={spec.sill:g} head={spec.head:g} "
                "has no valid closed polylines; ignored"
            )
    return openings, warnings


def _opening_points_at(openings: Sequence[Opening], z: float) -> list[tuple[float, float]]:
    """XY vertices of openings whose sill-to-head span covers ``z``."""
    points: list[tuple[float, float]] = []
    for opening in openings:
        spec = opening.spec
        if spec.sill - HEIGHT_EPS <= z <= spec.head + HEIGHT_EPS:
            for part in extrude_region.polygon_parts(opening.geometry):
                points.extend((float(x), float(y)) for x, y, *_ in part.exterior.coords)
    return points


def _wall_union(assigned: Mapping[tuple[str, int], tuple[Level, list[Any]]]) -> Any:
    """Union of every selected region polygon, for opening overlap warnings."""
    polygons = [part for _level, parts in assigned.values() for part in parts]
    return unary_union(polygons) if polygons else None


def _overlaps_area(first: Any, second: Any) -> bool:
    """Whether two polygon regions share positive area, not just a boundary."""
    return float(first.intersection(second).area) > AREA_EPS


def _active_openings(openings: Sequence[Opening], wall: Any) -> tuple[list[Opening], list[str]]:
    """Keep opening polygons overlapping any wall; warn once for unused ones."""
    warnings: list[str] = []
    active: list[Opening] = []
    for opening in openings:
        geometry = opening.geometry
        hits_wall = wall is not None and _overlaps_area(geometry, wall)
        if hits_wall:
            active.append(opening)
        else:
            spec = opening.spec
            warnings.append(
                f"opening on {spec.layer} sill={spec.sill:g} head={spec.head:g} "
                "overlaps no wall; ignored"
            )
    return active, warnings


def _slab_boundaries(z0: float, z1: float, openings: Sequence[Opening]) -> list[float]:
    """Sorted z cuts: the level ends plus every opening sill/head inside."""
    cuts = {z0, z1}
    for opening in openings:
        spec = opening.spec
        if spec.sill < z1 and spec.head > z0:
            cuts.add(min(max(spec.sill, z0), z1))
            cuts.add(min(max(spec.head, z0), z1))
    return sorted(cuts)


def _slab_geometry(region: Any, openings: Sequence[Opening], z0: float, z1: float) -> Any:
    """``region`` minus the openings live anywhere in ``[z0, z1]``."""
    geometry = region
    for opening in openings:
        spec = opening.spec
        if spec.sill < z1 and spec.head > z0:
            geometry = geometry.difference(opening.geometry)
            if geometry.is_empty:
                break
    return geometry


def _slabs(region: Any, openings: Sequence[Opening], z0: float, z1: float) -> list[Slab]:
    """Split ``[z0, z1]`` at opening heights and subtract live openings."""
    cuts = _slab_boundaries(z0, z1, openings)
    slabs: list[Slab] = []
    for low, high in zip(cuts, cuts[1:], strict=False):
        if high - low <= HEIGHT_EPS:
            continue
        geometry = _slab_geometry(region, openings, low, high)
        if not geometry.is_empty and geometry.area > AREA_EPS:
            slabs.append(Slab(low, high, geometry))
    return slabs


def _ring_coords(ring: Any) -> list[tuple[float, float]]:
    """Ring coordinates without the repeated closing point, duplicates dropped."""
    coords = [(float(x), float(y)) for x, y, *_ in ring.coords]
    if coords and coords[0] == coords[-1]:
        coords.pop()
    cleaned: list[tuple[float, float]] = []
    for point in coords:
        if not cleaned or math.dist(point, cleaned[-1]) > EDGE_EPS:
            cleaned.append(point)
    return cleaned


def _polygon_rings(part: Any) -> list[list[tuple[float, float]]]:
    """Exterior CCW then holes CW, each cleaned to three or more points."""
    oriented = orient(part, sign=1.0)
    rings = [_ring_coords(oriented.exterior)]
    rings.extend(_ring_coords(ring) for ring in oriented.interiors)
    return [ring for ring in rings if len(ring) >= MIN_RING_POINTS]


def _collinear(
    prev: tuple[float, float], point: tuple[float, float], nxt: tuple[float, float]
) -> bool:
    """True when ``point`` lies on the segment ``prev``-``nxt``."""
    cross = (point[0] - prev[0]) * (nxt[1] - prev[1]) - (point[1] - prev[1]) * (nxt[0] - prev[0])
    if abs(cross) > COLLINEAR_EPS:
        return False
    dot = (point[0] - prev[0]) * (point[0] - nxt[0]) + (point[1] - prev[1]) * (point[1] - nxt[1])
    return dot <= EDGE_EPS


def _clean_ring(ring: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """Drop consecutive duplicates and collinear vertices."""
    points = list(ring)
    changed = True
    while changed and len(points) > MIN_RING_POINTS:
        changed = False
        kept: list[tuple[float, float]] = []
        for index, point in enumerate(points):
            prev = points[index - 1]
            nxt = points[(index + 1) % len(points)]
            if _collinear(prev, point, nxt):
                changed = True
                continue
            kept.append(point)
        points = kept
    return points if len(points) >= MIN_RING_POINTS else []


def _densify_ring(
    ring: Sequence[tuple[float, float]], points: Sequence[tuple[float, float]]
) -> list[tuple[float, float]]:
    """Ring with opening vertices inserted on its edges, ends not repeated."""
    dense: list[tuple[float, float]] = []
    for index, start in enumerate(ring):
        end = ring[(index + 1) % len(ring)]
        edge = _edge_splits(start, end, points)
        dense.extend(edge[:-1])
    return dense


def _earcut_rings(
    part: Any, points: Sequence[tuple[float, float]]
) -> tuple[list[tuple[float, float]], list[int]]:
    """Flat XY vertices and ring end offsets for one polygon part."""
    rings = [_clean_ring(ring) for ring in _polygon_rings(part)]
    rings = [_densify_ring(ring, points) for ring in rings if len(ring) >= MIN_RING_POINTS]
    vertices: list[tuple[float, float]] = []
    ends: list[int] = []
    for ring in rings:
        vertices.extend(ring)
        ends.append(len(vertices))
    return vertices, ends


def _triangulate(vertices: Sequence[tuple[float, float]], ends: Sequence[int]) -> list[int]:
    """Earcut triangle indices over the flattened ring vertices."""
    if not vertices or not ends:
        return []
    earcut = importlib.import_module("mapbox_earcut")
    numpy = importlib.import_module("numpy")

    coords = numpy.asarray(vertices, dtype=numpy.float64)
    ring_ends = numpy.asarray(ends, dtype=numpy.uint32)
    return [int(index) for index in earcut.triangulate_float64(coords, ring_ends)]


def _emit_horizontal(
    builder: MeshBuilder,
    geometry: Any,
    z: float,
    upward: bool,
    split_points: Sequence[tuple[float, float]],
) -> None:
    """Cap ``geometry`` at ``z``; ``upward`` faces +Z, otherwise -Z."""
    for part in extrude_region.polygon_parts(geometry):
        vertices, ends = _earcut_rings(part, split_points)
        indices = _triangulate(vertices, ends)
        for start in range(0, len(indices), TRIANGLE_INDICES):
            tri = indices[start : start + TRIANGLE_INDICES]
            if len(tri) != TRIANGLE_INDICES:
                continue
            tri_points = [vertices[index] for index in tri]
            turn = xy_turn(*tri_points)
            if (upward and turn < 0) or (not upward and turn > 0):
                tri[1], tri[2] = tri[2], tri[1]
                tri_points[1], tri_points[2] = tri_points[2], tri_points[1]
            ia = builder.vertex(tri_points[0][0], tri_points[0][1], z)
            ib = builder.vertex(tri_points[1][0], tri_points[1][1], z)
            ic = builder.vertex(tri_points[2][0], tri_points[2][1], z)
            if (
                triangle_area(builder.vertices[ia], builder.vertices[ib], builder.vertices[ic])
                > AREA_EPS
            ):
                builder.face(ia, ib, ic)


def _edge_splits(
    start: tuple[float, float], end: tuple[float, float], points: Sequence[tuple[float, float]]
) -> list[tuple[float, float]]:
    """``start``-``end`` split at opening vertices lying on the segment."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length2 = dx * dx + dy * dy
    if length2 <= EDGE_EPS:
        return [start, end]
    cuts = {0.0, 1.0}
    for point in points:
        px, py = point[0] - start[0], point[1] - start[1]
        along = (px * dx + py * dy) / length2
        across = abs(px * dy - py * dx) / math.sqrt(length2)
        if SPLIT_EPS < along < 1.0 - SPLIT_EPS and across <= SPLIT_EPS:
            cuts.add(along)
    ordered = sorted(cuts)
    return [(start[0] + dx * cut, start[1] + dy * cut) for cut in ordered]


def _orient_face(
    builder: MeshBuilder, coords: list[int], desired: tuple[float, float, float]
) -> None:
    """Append a triangle wound so its normal follows ``desired``."""
    a, b, c = (builder.vertices[index] for index in coords)
    ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    ac = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    normal = (
        ab[1] * ac[2] - ab[2] * ac[1],
        ab[2] * ac[0] - ab[0] * ac[2],
        ab[0] * ac[1] - ab[1] * ac[0],
    )
    if sum(n * d for n, d in zip(normal, desired, strict=True)) < 0:
        coords[1], coords[2] = coords[2], coords[1]
    builder.face(*coords)


def _emit_vertical_face(
    builder: MeshBuilder,
    start: tuple[float, float],
    end: tuple[float, float],
    z0: float,
    z1: float,
    low_points: Sequence[tuple[float, float]],
    high_points: Sequence[tuple[float, float]],
) -> None:
    """One vertical face whose bottom and top edges may subdivide differently."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    if length <= EDGE_EPS:
        return
    bottom = _edge_splits(start, end, low_points)
    top = _edge_splits(start, end, high_points)
    flat = [((point[0] - start[0]) * dx + (point[1] - start[1]) * dy, z0) for point in bottom]
    flat += [
        ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy, z1) for point in reversed(top)
    ]
    bottom_count = len(bottom)
    top_count = len(top)
    desired = (dy / length, -dx / length, 0.0)
    for triangle in strip_triangles(flat):
        coords = []
        for position in triangle:
            if position < bottom_count:
                xy = bottom[position]
                coords.append(builder.vertex(xy[0], xy[1], z0))
            else:
                xy = top[top_count - 1 - (position - bottom_count)]
                coords.append(builder.vertex(xy[0], xy[1], z1))
        _orient_face(builder, coords, desired)


def _emit_ring_side(
    builder: MeshBuilder,
    ring: Sequence[tuple[float, float]],
    z0: float,
    z1: float,
    low_points: Sequence[tuple[float, float]],
    high_points: Sequence[tuple[float, float]],
) -> None:
    """Vertical faces for one oriented ring between two heights."""
    for index, start in enumerate(ring):
        end = ring[(index + 1) % len(ring)]
        _emit_vertical_face(builder, start, end, z0, z1, low_points, high_points)


def _emit_sides(
    builder: MeshBuilder,
    geometry: Any,
    z0: float,
    z1: float,
    low_points: Sequence[tuple[float, float]],
    high_points: Sequence[tuple[float, float]],
) -> None:
    """Vertical faces for every exterior and hole ring of ``geometry``."""
    for part in extrude_region.polygon_parts(geometry):
        for ring in _polygon_rings(part):
            cleaned = _clean_ring(ring)
            if len(cleaned) >= MIN_RING_POINTS:
                _emit_ring_side(builder, cleaned, z0, z1, low_points, high_points)


def _emit_interface(
    builder: MeshBuilder,
    below: Any,
    above: Any,
    z: float,
    points: Sequence[tuple[float, float]],
) -> None:
    """Horizontal faces where two stacked slab regions differ."""
    _emit_horizontal(builder, below.difference(above), z, True, points)
    _emit_horizontal(builder, above.difference(below), z, False, points)


def _emit_slabs(builder: MeshBuilder, slabs: Sequence[Slab], openings: Sequence[Opening]) -> None:
    """Sides for every slab plus caps only where the stack changes."""
    if not slabs:
        return
    for slab in slabs:
        _emit_sides(
            builder,
            slab.geometry,
            slab.z0,
            slab.z1,
            _opening_points_at(openings, slab.z0),
            _opening_points_at(openings, slab.z1),
        )
    first, top = slabs[0], slabs[-1]
    _emit_horizontal(
        builder, first.geometry, first.z0, False, _opening_points_at(openings, first.z0)
    )
    _emit_horizontal(builder, top.geometry, top.z1, True, _opening_points_at(openings, top.z1))
    for lower, upper in zip(slabs, slabs[1:], strict=False):
        _emit_interface(
            builder,
            lower.geometry,
            upper.geometry,
            lower.z1,
            _opening_points_at(openings, lower.z1),
        )


def _write_obj(path: Path, name: str, layers: Mapping[str, tuple[str, MeshBuilder]]) -> None:
    """One ``o`` object, one ``usemtl`` per layer, welded 1-based faces."""
    lines = [f"o {name}"]
    offset = 0
    for _fold, (display, builder) in layers.items():
        lines.append(f"usemtl {display}")
        for x, y, z in builder.vertices:
            lines.append(f"v {x:.10g} {y:.10g} {z:.10g}")
        for a, b, c in builder.faces:
            lines.append(f"f {a + offset + 1} {b + offset + 1} {c + offset + 1}")
        offset += len(builder.vertices)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_mtl(path: Path, layers: Sequence[str]) -> None:
    """One material per layer."""
    lines: list[str] = []
    for index, layer in enumerate(layers):
        colour = extrude_view.LAYER_COLORS[index % len(extrude_view.LAYER_COLORS)]
        lines.extend(
            [
                f"newmtl {layer}",
                f"Kd {colour[0]:.3f} {colour[1]:.3f} {colour[2]:.3f}",
                "Ns 10",
                "",
            ]
        )
    path.write_text("\n".join(lines), encoding="utf-8")


def run_extrude(
    params: Mapping[str, Any], out_dir: Path, piece_dir: Path, tool: Mapping[str, str]
) -> dict[str, Any]:
    """Build ``<name>.obj/.mtl/.json/.view.png`` from a layered DXF."""
    name = _checked_name(params)
    dxf_path = _resolve_dxf(params.get("dxf"), piece_dir)
    levels = _levels(params.get("levels"))
    opening_specs = _openings(params.get("openings"))
    doc = occlab.read_dxf(dxf_path)
    metres_per_unit = sheets.drawing_mm_per_unit(doc) / 1000.0
    layer_names = [level.layer for level in levels] + [spec.layer for spec in opening_specs]
    found = extrude_region.extract_polygons(doc, layer_names, metres_per_unit)
    warnings = _ignored_warnings(found)
    regions = {
        fold: extrude_region.build_layer_region(record["polygons"])
        for fold, record in found.items()
    }
    assigned, match_warnings = _assign_parts(regions, levels)
    warnings.extend(match_warnings)
    openings, empty_warnings = _opening_geometry(found, opening_specs)
    warnings.extend(empty_warnings)
    wall = _wall_union(assigned)
    openings, opening_warnings = _active_openings(openings, wall)
    warnings.extend(opening_warnings)
    meshes, stats = _build_layer_meshes(assigned, openings)
    facts = extrude_output.facts(name, stats, warnings)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = out_dir / name
    _write_obj(stem.with_suffix(".obj"), name, meshes)
    _write_mtl(stem.with_suffix(".mtl"), [display for display, _builder in meshes.values()])
    (stem.with_suffix(".json")).write_text(
        json.dumps(facts, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
    )
    extrude_view.render_view(meshes, stem.with_suffix(".view.png"), name)
    return {
        "tool": dict(tool),
        "assets": extrude_output.assets(name, stem, facts, dxf_path, params),
    }


def _build_layer_meshes(
    assigned: Mapping[tuple[str, int], tuple[Level, list[Any]]],
    openings: Sequence[Opening],
) -> tuple[dict[str, tuple[str, MeshBuilder]], dict[str, dict[str, Any]]]:
    """Extrude every level group into one welded mesh per layer."""
    meshes: dict[str, tuple[str, MeshBuilder]] = {}
    stats: dict[str, dict[str, Any]] = {}
    groups: dict[str, list[tuple[Level, list[Any]]]] = {}
    for (fold, _index), entry in assigned.items():
        groups.setdefault(fold, []).append(entry)
    for fold, entries in groups.items():
        builder = MeshBuilder()
        parts: list[Any] = []
        slabs: list[Slab] = []
        for level, group_parts in entries:
            region = unary_union(group_parts)
            active = [opening for opening in openings if _overlaps_area(opening.geometry, region)]
            group_slabs = _slabs(region, active, level.z0, level.z1)
            _emit_slabs(builder, group_slabs, active)
            parts.extend(group_parts)
            slabs.extend(group_slabs)
        display = entries[0][0].layer
        meshes[fold] = (display, builder)
        stats[fold] = extrude_output.layer_stats(parts, slabs, builder.bounds())
        stats[fold]["layer"] = display
    return meshes, stats
