"""Parcel boundary projection, DXF drafting on ``C-LOTE``, and JSON metrics."""

from __future__ import annotations

import importlib
import json
import math
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import contours

MIN_VERTICES = 3
COORD_PAIR_LEN = 2
WGS84_EPSG = 4326
MAX_LAT_DEG = 90.0
MAX_LON_DEG = 180.0


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _find_descendant(root: ET.Element, target: str) -> ET.Element | None:
    for elem in root.iter():
        if _local_tag(elem.tag) == target:
            return elem
    return None


def _strip_closing(coords: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if (
        len(coords) > 1
        and math.isclose(coords[0][0], coords[-1][0], abs_tol=1e-11)
        and math.isclose(coords[0][1], coords[-1][1], abs_tol=1e-11)
    ):
        coords = coords[:-1]
    if len(coords) < MIN_VERTICES:
        raise ValueError("parcel boundary needs at least three vertices")
    return coords


def _read_kml(path: Path) -> list[tuple[float, float]]:
    """Read the first polygon outer ring from a KML file as ``(lat, lon)``."""
    root = ET.fromstring(path.read_text(encoding="utf-8"))
    polygon = _find_descendant(root, "Polygon")
    scope = polygon if polygon is not None else root
    outer = _find_descendant(scope, "outerBoundaryIs")
    ring = _find_descendant(outer if outer is not None else scope, "LinearRing")
    coords_el = _find_descendant(ring if ring is not None else scope, "coordinates")
    if coords_el is None or not (coords_el.text or "").strip():
        raise ValueError(f"{path.name}: no polygon outer ring coordinates found in KML")
    points: list[tuple[float, float]] = []
    for token in coords_el.text.strip().split():
        parts = token.split(",")
        if len(parts) < COORD_PAIR_LEN:
            raise ValueError(f"{path.name}: malformed KML coordinate {token!r}")
        lon, lat = float(parts[0]), float(parts[1])
        points.append((lat, lon))
    return _strip_closing(points)


def _first_polygon_ring(node: Any) -> list[Any] | None:
    """Find the outer ring coordinates of the first Polygon in a GeoJSON node."""
    if not isinstance(node, Mapping):
        return None
    kind = node.get("type")
    result: list[Any] | None = None
    if kind in ("FeatureCollection", "GeometryCollection"):
        children = node.get("features" if kind == "FeatureCollection" else "geometries") or []
        for child in children:
            result = _first_polygon_ring(child)
            if result is not None:
                break
    elif kind == "Feature":
        result = _first_polygon_ring(node.get("geometry"))
    elif kind == "Polygon":
        rings = node.get("coordinates") or []
        result = list(rings[0]) if rings else None
    elif kind == "MultiPolygon":
        polys = node.get("coordinates") or []
        result = list(polys[0][0]) if polys and polys[0] else None
    return result


def _geojson_crs_transformer(crs_obj: Any, filename: str) -> tuple[Any | None, int | None]:
    """Return ``(transformer, declared_epsg)`` for a GeoJSON ``crs`` member."""
    if crs_obj is None:
        return None, None
    if not isinstance(crs_obj, Mapping) or crs_obj.get("type") != "name":
        raise ValueError(f"{filename}: invalid GeoJSON crs {crs_obj!r}")
    props = crs_obj.get("properties")
    name = props.get("name") if isinstance(props, Mapping) else None
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"{filename}: invalid GeoJSON crs {crs_obj!r}")
    pyproj = importlib.import_module("pyproj")
    try:
        crs = pyproj.CRS.from_user_input(name)
    except Exception as exc:
        raise ValueError(f"{filename}: invalid GeoJSON crs {name!r}: {exc}") from exc
    if crs == pyproj.CRS.from_epsg(WGS84_EPSG):
        return None, None
    epsg = crs.to_epsg()
    declared_epsg = epsg if (crs.is_projected and epsg is not None) else None
    return pyproj.Transformer.from_crs(crs, "EPSG:4326", always_xy=True), declared_epsg


def _read_geojson(path: Path) -> tuple[list[tuple[float, float]], int | None]:
    """Read the first polygon outer ring as ``(lat, lon)`` and its projected EPSG."""
    data = json.loads(path.read_text(encoding="utf-8"))
    ring = _first_polygon_ring(data)
    if not ring:
        raise ValueError(f"{path.name}: no polygon outer ring found in GeoJSON")
    transformer, declared_epsg = _geojson_crs_transformer(
        data.get("crs") if isinstance(data, Mapping) else None, path.name
    )
    if transformer is None:
        points = [(float(pt[1]), float(pt[0])) for pt in ring]
    else:
        points = []
        for pt in ring:
            lon, lat = transformer.transform(float(pt[0]), float(pt[1]))
            points.append((float(lat), float(lon)))
    return _strip_closing(points), declared_epsg


def _validate_wgs84(coords: Sequence[tuple[float, float]]) -> None:
    """Ensure all ``(lat, lon)`` coordinates are finite and within WGS 84 bounds."""
    for lat, lon in coords:
        if (
            not math.isfinite(lat)
            or not math.isfinite(lon)
            or not (-MAX_LAT_DEG <= lat <= MAX_LAT_DEG)
            or not (-MAX_LON_DEG <= lon <= MAX_LON_DEG)
        ):
            raise ValueError(
                f"coordinate ({lat}, {lon}) is outside WGS 84 lon/lat bounds "
                "(-90..90 lat, -180..180 lon); coordinates must either be WGS 84 degrees "
                "or declare a GeoJSON crs member"
            )


def _resolve_path(raw: Any, piece_dir: Path) -> Path:
    path = Path(str(raw))
    return path if path.is_absolute() else piece_dir / path


def _load_boundary(
    params: Mapping[str, Any], piece_dir: Path
) -> tuple[list[tuple[float, float]], list[str], int | None]:
    sources = [k for k in ("points", "kml", "geojson") if params.get(k) is not None]
    if len(sources) != 1:
        raise ValueError("exactly one of points, kml, or geojson must be provided")
    kind = sources[0]
    if kind == "points":
        raw_pts = params["points"]
        if not isinstance(raw_pts, Sequence) or len(raw_pts) < MIN_VERTICES:
            raise ValueError("points must have at least 3 items")
        pts = _strip_closing([(float(item["lat"]), float(item["lon"])) for item in raw_pts])
        _validate_wgs84(pts)
        return pts, [], None
    path = _resolve_path(params[kind], piece_dir)
    if kind == "kml":
        pts = _read_kml(path)
        declared_epsg: int | None = None
    else:
        pts, declared_epsg = _read_geojson(path)
    _validate_wgs84(pts)
    return pts, [str(path)], declared_epsg


def _project_boundary(
    latlons: Sequence[tuple[float, float]],
    origin_raw: Any,
    epsg: int | None = None,
) -> tuple[list[tuple[float, float]], tuple[float, float], str, str, tuple[float, float]]:
    """Project boundary to projected metres shifted to ``origin`` (or centroid)."""
    shapely_geom = importlib.import_module("shapely.geometry")
    if isinstance(origin_raw, Mapping):
        o_lat = float(origin_raw["lat"])
        o_lon = float(origin_raw["lon"])
        _validate_wgs84([(o_lat, o_lon)])
        crs_code, utm_zone, fwd, _inv = contours._projection_transformer(o_lat, o_lon, epsg)
        off_x, off_y = fwd.transform(o_lon, o_lat)
        utm_pts = [fwd.transform(lon, lat) for lat, lon in latlons]
    else:
        mean_lat = sum(lat for lat, _lon in latlons) / len(latlons)
        mean_lon = sum(lon for _lat, lon in latlons) / len(latlons)
        crs_code, utm_zone, fwd, inv = contours._projection_transformer(mean_lat, mean_lon, epsg)
        utm_pts = [fwd.transform(lon, lat) for lat, lon in latlons]
        centroid = shapely_geom.Polygon(utm_pts).centroid
        off_x, off_y = float(centroid.x), float(centroid.y)
        o_lon, o_lat = inv.transform(off_x, off_y)
    shifted = [(float(x) - float(off_x), float(y) - float(off_y)) for x, y in utm_pts]
    return shifted, (float(o_lat), float(o_lon)), crs_code, utm_zone, (float(off_x), float(off_y))


def run_parcel(
    params: Mapping[str, Any], out_dir: Path, piece_dir: Path, archdraw: Any
) -> dict[str, Any]:
    """Execute ``terrain.parcel`` and return tool + asset records."""
    shapely_geom = importlib.import_module("shapely.geometry")
    name = str(params["name"])
    latlons, input_paths, declared_epsg = _load_boundary(params, piece_dir)
    if params.get("dxf"):
        input_paths.append(str(_resolve_path(params["dxf"], piece_dir)))
    epsg = params.get("epsg")
    if epsg is None and declared_epsg is not None:
        epsg = declared_epsg
    xy_pts, (o_lat, o_lon), crs_code, utm_zone, (off_x, off_y) = _project_boundary(
        latlons, params.get("origin"), epsg
    )
    polygon = shapely_geom.Polygon(xy_pts)
    area_m2 = round(float(polygon.area), 4)
    if area_m2 <= 0:
        raise ValueError("parcel boundary encloses zero area")
    sides = [
        math.hypot(b[0] - a[0], b[1] - a[1])
        for a, b in zip(xy_pts, [*xy_pts[1:], xy_pts[0]], strict=True)
    ]
    perimeter_m = round(sum(sides), 4)
    text_height = max(0.5, min(5.0, perimeter_m / 80.0))

    out_dir.mkdir(parents=True, exist_ok=True)
    stem = out_dir / name
    doc = contours._load_or_new_dxf(params.get("dxf"), piece_dir, archdraw)
    msp = doc.modelspace()
    msp.add_lwpolyline(xy_pts, close=True, dxfattribs={"layer": "C-LOTE"})
    for a, b, side_len in zip(xy_pts, [*xy_pts[1:], xy_pts[0]], sides, strict=True):
        mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
        msp.add_text(
            f"{side_len:.2f} m",
            height=text_height,
            dxfattribs={"layer": "C-LOTE", "insert": mid},
        )
    doc.saveas(str(stem.with_suffix(".dxf")))

    payload: dict[str, Any] = {
        "area_m2": area_m2,
        "crs": crs_code,
        "perimeter_m": perimeter_m,
        "sides_m": [round(s, 4) for s in sides],
        "vertices_m": [[round(x, 4), round(y, 4)] for x, y in xy_pts],
        "origin": {"lat": round(o_lat, 8), "lon": round(o_lon, 8)},
        "utm_zone": utm_zone,
        "offset_m": {"easting": round(off_x, 4), "northing": round(off_y, 4)},
    }
    stem.with_suffix(".json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    props = {
        "area_m2": area_m2,
        "crs": crs_code,
        "perimeter_m": perimeter_m,
        "utm_zone": utm_zone,
    }
    files = [(f"{name}.dxf", "image/vnd.dxf"), (f"{name}.json", "application/json")]
    assets = [
        {
            "file": fn,
            "name": name,
            "kind": "cad",
            "mime": m,
            "properties": dict(props),
            "params": dict(params),
            "seed": None,
            "inputs": input_paths,
        }
        for fn, m in files
    ]
    return {"tool": {"name": "Copernicus DEM + ezdxf", "version": "0.3.2"}, "assets": assets}
