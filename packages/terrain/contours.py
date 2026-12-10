"""Copernicus DEM GLO-30 contour extraction, terrain mesh, and JSON receipt."""

from __future__ import annotations

import importlib
import json
import math
import re
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ATTRIBUTION = (
    "produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and "
    "© Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by "
    "the European Union and ESA; all rights reserved."
)
APPROX_WARNING = (
    "Copernicus DEM GLO-30 is a surface model with 30 m cells and an absolute "
    "vertical accuracy below 4 m at 90% confidence; elevations are approximate "
    "and a project going to construction requires a topographic survey."
)
REQUIRED_LAYERS = ("C-TOPO-CURVAS", "C-TOPO-MAESTRAS", "C-TOPO-COTAS")
TILE_BASE_URL = "https://copernicus-dem-30m.s3.amazonaws.com"
HTTP_TIMEOUT_S = "30"
MAX_ATTEMPTS = 3
BACKOFF_BASE_S = 1.0
MARGIN_M = 60.0
MIN_GRID_DIM = 2
MIN_CLOSED_PTS = 3
GRADIENT_EPS = 1e-9
LABEL_HEIGHT_MM = 2.0
SCALE_LW_THRESHOLD = 500
INTERMEDIATE_LW_LARGE_SCALE = 18
STATUS_RE = re.compile(r"(?:HTTP\s+(?:response\s+)?code[:\s]+|\b)([45]\d{2})\b", re.I)


class DownloadFailedError(ValueError):
    """Raised when reading a Copernicus DEM tile fails after retries."""


def _tile_id(lat_sw: int, lon_sw: int) -> str:
    ns, ew = ("N" if lat_sw >= 0 else "S"), ("E" if lon_sw >= 0 else "W")
    return f"Copernicus_DSM_COG_10_{ns}{abs(lat_sw):02d}_00_{ew}{abs(lon_sw):03d}_00_DEM"


def _build_tile_url(lat: float | int, lon: float | int) -> str:
    """Build the anonymous S3 HTTPS URL for the 1-degree Copernicus DEM tile."""
    name = _tile_id(math.floor(lat), math.floor(lon))
    return f"{TILE_BASE_URL}/{name}/{name}.tif"


def _utm_transformer(lat: float, lon: float) -> tuple[str, Any, Any]:
    """Return ``(utm_zone, forward_transformer, inverse_transformer)``."""
    pyproj = importlib.import_module("pyproj")
    zone = max(1, min(60, int(math.floor((lon + 180.0) / 6.0)) + 1))
    hemi = "N" if lat >= 0 else "S"
    epsg = (32600 if lat >= 0 else 32700) + zone
    fwd = pyproj.Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    inv = pyproj.Transformer.from_crs(f"EPSG:{epsg}", "EPSG:4326", always_xy=True)
    return f"{zone}{hemi}", fwd, inv


def _projection_transformer(
    lat: float, lon: float, epsg: int | None = None
) -> tuple[str, str, Any, Any]:
    """Return ``(crs_code, utm_zone_label, forward_transformer, inverse_transformer)``."""
    if epsg is None:
        utm_zone, fwd, inv = _utm_transformer(lat, lon)
        zone = max(1, min(60, int(math.floor((lon + 180.0) / 6.0)) + 1))
        utm_epsg = (32600 if lat >= 0 else 32700) + zone
        return f"EPSG:{utm_epsg}", utm_zone, fwd, inv
    if isinstance(epsg, bool):
        raise ValueError(f"invalid EPSG code: {epsg!r}")
    pyproj = importlib.import_module("pyproj")
    try:
        epsg_int = int(epsg)
        crs = pyproj.CRS.from_epsg(epsg_int)
    except Exception as exc:
        raise ValueError(f"unknown EPSG code: {epsg!r}: {exc}") from exc
    if not crs.is_projected:
        raise ValueError(f"EPSG:{epsg_int} is not a projected CRS")
    code = f"EPSG:{epsg_int}"
    fwd = pyproj.Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    inv = pyproj.Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    return code, code, fwd, inv


def _http_status(exc: BaseException) -> str:
    msg = str(exc)
    match = STATUS_RE.search(msg)
    if match:
        return match.group(1)
    return "timeout" if "timeout" in msg.lower() or "timed out" in msg.lower() else "unknown"


def _read_tile_window(url: str, bounds: tuple[float, float, float, float]) -> tuple[Any, Any]:
    """Read a clipped tile window with 1-cell margin over HTTPS range requests."""
    np = importlib.import_module("numpy")
    rasterio = importlib.import_module("rasterio")
    windows = importlib.import_module("rasterio.windows")
    env_opts = {
        "AWS_NO_SIGN_REQUEST": "YES",
        "CPL_VSIL_CURL_USE_HEAD": "NO",
        "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
        "VSI_CACHE": "FALSE",
        "CPL_VSIL_CURL_CACHE_SIZE": "0",
        "GDAL_HTTP_TIMEOUT": HTTP_TIMEOUT_S,
        "GDAL_HTTP_CONNECTTIMEOUT": HTTP_TIMEOUT_S,
        "GDAL_HTTP_MAX_RETRY": "0",
    }
    last_exc: BaseException | None = None
    for attempt in range(MAX_ATTEMPTS):
        try:
            with rasterio.Env(**env_opts), rasterio.open(url) as src:
                win = windows.from_bounds(*bounds, transform=src.transform)
                r0, c0 = max(0, math.floor(win.row_off) - 1), max(0, math.floor(win.col_off) - 1)
                r1 = min(src.height, math.ceil(win.row_off + win.height) + 1)
                c1 = min(src.width, math.ceil(win.col_off + win.width) + 1)
                if r1 <= r0 or c1 <= c0:
                    raise ValueError("requested bounds do not intersect tile")
                clipped = windows.Window(c0, r0, c1 - c0, r1 - r0)
                arr = src.read(1, window=clipped).astype(np.float64)
                if src.nodata is not None:
                    arr = np.where(arr == src.nodata, 0.0, arr)
                return arr, src.window_transform(clipped)
        except Exception as exc:  # catch-all: retry transient HTTP/range errors
            last_exc = exc
            if attempt + 1 < MAX_ATTEMPTS:
                time.sleep(BACKOFF_BASE_S * (2**attempt))
    raise DownloadFailedError(f"download_failed: {url} (HTTP {_http_status(last_exc)}): {last_exc}")


def _merge_windows(parts: list[tuple[Any, Any]]) -> tuple[Any, Any]:
    if len(parts) == 1:
        return parts[0]
    np = importlib.import_module("numpy")
    rio_io, rio_merge = (
        importlib.import_module("rasterio.io"),
        importlib.import_module("rasterio.merge"),
    )
    memfiles, datasets = [], []
    try:
        for arr, transform in parts:
            mf = rio_io.MemoryFile()
            memfiles.append(mf)
            ds = mf.open(
                driver="GTiff",
                height=arr.shape[0],
                width=arr.shape[1],
                count=1,
                dtype="float64",
                crs="EPSG:4326",
                transform=transform,
            )
            ds.write(arr, 1)
            datasets.append(ds)
        merged, out_transform = rio_merge.merge(datasets)
        return merged[0].astype(np.float64), out_transform
    finally:
        for ds in datasets:
            ds.close()
        for mf in memfiles:
            mf.close()


def _download_window(
    centre: tuple[float, float], radius_m: float
) -> tuple[Any, Any, Any, list[str]]:
    """Fetch the DEM window covering ``centre`` +- ``radius_m`` + 1-cell margin."""
    np = importlib.import_module("numpy")
    lat, lon = float(centre[0]), float(centre[1])
    _zone, fwd, inv = _utm_transformer(lat, lon)
    cx, cy = fwd.transform(lon, lat)
    span = float(radius_m) + MARGIN_M
    c_lons, c_lats = inv.transform(
        [cx - span, cx + span, cx + span, cx - span],
        [cy - span, cy - span, cy + span, cy + span],
    )
    bounds = (min(c_lons), min(c_lats), max(c_lons), max(c_lats))
    tile_coords: list[tuple[int, int]] = []
    for t_lat in range(math.floor(bounds[1]), math.floor(bounds[3]) + 1):
        for t_lon in range(math.floor(bounds[0]), math.floor(bounds[2]) + 1):
            pair = (max(-90, min(89, t_lat)), ((t_lon + 180) % 360) - 180)
            if pair not in tile_coords:
                tile_coords.append(pair)
    parts, tiles = [], []
    for t_lat, t_lon in tile_coords:
        tiles.append(_tile_id(t_lat, t_lon))
        parts.append(_read_tile_window(_build_tile_url(t_lat, t_lon), bounds))
    arr, transform = _merge_windows(parts)
    ny, nx = arr.shape
    lons_1d = transform.c + (np.arange(nx, dtype=np.float64) + 0.5) * transform.a
    lats_1d = transform.f + (np.arange(ny, dtype=np.float64) + 0.5) * transform.e
    if transform.e < 0:
        lats_1d, arr = lats_1d[::-1].copy(), arr[::-1, :].copy()
    return lons_1d, lats_1d, arr, tiles


def _smooth3x3(grid: Any) -> Any:
    """Apply a 3x3 box filter using NumPy without SciPy."""
    np = importlib.import_module("numpy")
    arr = np.asarray(grid, dtype=np.float64)
    if arr.shape[0] < MIN_GRID_DIM or arr.shape[1] < MIN_GRID_DIM:
        return arr.copy()
    p = np.pad(arr, 1, mode="edge")
    return (
        p[:-2, :-2]
        + p[:-2, 1:-1]
        + p[:-2, 2:]
        + p[1:-1, :-2]
        + p[1:-1, 1:-1]
        + p[1:-1, 2:]
        + p[2:, :-2]
        + p[2:, 1:-1]
        + p[2:, 2:]
    ) / 9.0


def _resample_axis(coords: Any, lo: float, hi: float, cell_m: float) -> tuple[Any, Any, Any]:
    """Build resampled 1D coordinates, lower-cell indices, and weights."""
    np = importlib.import_module("numpy")
    axis = np.arange(lo, hi, cell_m, dtype=np.float64)
    if axis.size == 0:
        axis = np.array([lo, hi], dtype=np.float64)
    elif axis.size < MIN_GRID_DIM or axis[-1] < hi - GRADIENT_EPS:
        axis = np.append(axis, hi)
    idx = np.clip(np.searchsorted(coords, axis) - 1, 0, len(coords) - 2)
    span = coords[idx + 1] - coords[idx]
    t = np.where(span != 0, (axis - coords[idx]) / span, 0.0)
    return axis, idx, np.clip(t, 0.0, 1.0)


def _resample_bilinear(
    x_grid: Any, y_grid: Any, z_grid: Any, cell_m: float
) -> tuple[Any, Any, Any]:
    """Bilinearly resample ``z_grid`` onto a regular ``cell_m`` grid using NumPy."""
    np = importlib.import_module("numpy")
    if cell_m <= 0:
        raise ValueError(f"resample-m must be positive, got {cell_m!r}")
    x_arr = np.asarray(x_grid, dtype=np.float64)
    y_arr = np.asarray(y_grid, dtype=np.float64)
    z_arr = np.asarray(z_grid, dtype=np.float64)
    if z_arr.shape[0] < MIN_GRID_DIM or z_arr.shape[1] < MIN_GRID_DIM:
        return x_arr.copy(), y_arr.copy(), z_arr.copy()
    xs_new, ci, tx = _resample_axis(
        x_arr[0, :], float(x_arr.min()), float(x_arr.max()), float(cell_m)
    )
    ys_new, ri, ty = _resample_axis(
        y_arr[:, 0], float(y_arr.min()), float(y_arr.max()), float(cell_m)
    )
    z00 = z_arr[ri[:, None], ci[None, :]]
    z10 = z_arr[ri[:, None], ci[None, :] + 1]
    z01 = z_arr[ri[:, None] + 1, ci[None, :]]
    z11 = z_arr[ri[:, None] + 1, ci[None, :] + 1]
    tx2, ty2 = tx[None, :], ty[:, None]
    z_new = (
        z00 * (1.0 - tx2) * (1.0 - ty2)
        + z10 * tx2 * (1.0 - ty2)
        + z01 * (1.0 - tx2) * ty2
        + z11 * tx2 * ty2
    )
    x_new, y_new = np.meshgrid(xs_new, ys_new)
    return x_new, y_new, z_new


def _interp_centre(x_grid: Any, y_grid: Any, z_grid: Any) -> float:
    np = importlib.import_module("numpy")
    xs, ys = x_grid[0, :], y_grid[:, 0]
    if xs[0] <= 0.0 <= xs[-1] and ys[0] <= 0.0 <= ys[-1]:
        ci = int(np.clip(np.searchsorted(xs, 0.0) - 1, 0, len(xs) - 2))
        ri = int(np.clip(np.searchsorted(ys, 0.0) - 1, 0, len(ys) - 2))
        dx, dy = float(xs[ci + 1] - xs[ci]), float(ys[ri + 1] - ys[ri])
        tx = (0.0 - float(xs[ci])) / dx if dx != 0 else 0.0
        ty = (0.0 - float(ys[ri])) / dy if dy != 0 else 0.0
        return (
            float(z_grid[ri, ci]) * (1 - tx) * (1 - ty)
            + float(z_grid[ri, ci + 1]) * tx * (1 - ty)
            + float(z_grid[ri + 1, ci]) * (1 - tx) * ty
            + float(z_grid[ri + 1, ci + 1]) * tx * ty
        )
    return float(z_grid.flat[int(np.argmin(x_grid**2 + y_grid**2))])


def _draw_contours(
    doc: Any, x_grid: Any, y_grid: Any, z_grid: Any, params: Mapping[str, Any]
) -> None:
    np = importlib.import_module("numpy")
    contourpy = importlib.import_module("contourpy")
    interval_m = float(params.get("interval-m", 1.0))
    index_every = int(params.get("index-every", 5))
    scale = int(params.get("scale", 1000))
    label_intermediates = bool(params.get("label-intermediates", False))
    if scale >= SCALE_LW_THRESHOLD:
        doc.layers.get("C-TOPO-CURVAS").dxf.lineweight = INTERMEDIATE_LW_LARGE_SCALE
    text_height, msp = LABEL_HEIGHT_MM * scale / 1000.0, doc.modelspace()
    gen = contourpy.contour_generator(x=x_grid, y=y_grid, z=z_grid)
    k_min = math.ceil(float(np.min(z_grid)) / interval_m)
    k_max = math.floor(float(np.max(z_grid)) / interval_m)
    for k in range(k_min, k_max + 1):
        level, is_master = round(k * interval_m, 9), k % index_every == 0
        layer = "C-TOPO-MAESTRAS" if is_master else "C-TOPO-CURVAS"
        for line in gen.lines(level):
            closed = len(line) >= MIN_CLOSED_PTS and bool(np.allclose(line[0], line[-1]))
            pts = [(float(p[0]), float(p[1])) for p in (line[:-1] if closed else line)]
            if len(pts) < MIN_GRID_DIM:
                continue
            msp.add_lwpolyline(
                pts, close=closed, dxfattribs={"layer": layer, "elevation": float(level)}
            )
            if is_master or label_intermediates:
                mx, my = pts[len(pts) // 2]
                msp.add_text(
                    f"{level:g}",
                    height=text_height,
                    dxfattribs={"layer": "C-TOPO-COTAS", "insert": (mx, my)},
                )


def _write_obj(path: Path, x_grid: Any, y_grid: Any, z_rel: Any) -> tuple[int, int]:
    ny, nx = z_rel.shape
    lines = ["# terrain mesh (metres, relative to centre)"]
    lines.extend(
        f"v {x_grid[r, c]:.4f} {y_grid[r, c]:.4f} {z_rel[r, c]:.4f}"
        for r in range(ny)
        for c in range(nx)
    )
    faces, normals = [], []
    for r in range(ny - 1):
        for c in range(nx - 1):
            v00, v10 = r * nx + c + 1, r * nx + c + 2
            v11, v01 = (r + 1) * nx + c + 2, (r + 1) * nx + c + 1
            for i0, i1, i2 in ((v00, v10, v11), (v00, v11, v01)):
                pa = (x_grid.flat[i0 - 1], y_grid.flat[i0 - 1], z_rel.flat[i0 - 1])
                pb = (x_grid.flat[i1 - 1], y_grid.flat[i1 - 1], z_rel.flat[i1 - 1])
                pc = (x_grid.flat[i2 - 1], y_grid.flat[i2 - 1], z_rel.flat[i2 - 1])
                ux, uy, uz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
                vx, vy, vz = pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]
                nx_v, ny_v, nz_v = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
                tri = (i0, i2, i1) if nz_v < 0 else (i0, i1, i2)
                if nz_v < 0:
                    nx_v, ny_v, nz_v = -nx_v, -ny_v, -nz_v
                norm = math.sqrt(nx_v * nx_v + ny_v * ny_v + nz_v * nz_v) or 1.0
                normals.append((nx_v / norm, ny_v / norm, nz_v / norm))
                faces.append(tri)
    lines.extend(f"vn {nx_v:.6f} {ny_v:.6f} {nz_v:.6f}" for nx_v, ny_v, nz_v in normals)
    lines.extend(f"f {a}//{i} {b}//{i} {d}//{i}" for i, (a, b, d) in enumerate(faces, start=1))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ny * nx, len(faces)


def _site_metrics(x_grid: Any, y_grid: Any, z_grid: Any, radius_m: float) -> dict[str, float]:
    np = importlib.import_module("numpy")
    dz_dy, dz_dx = np.gradient(z_grid)
    dx_g, dy_g = np.gradient(x_grid, axis=1), np.gradient(y_grid, axis=0)
    dx_safe = np.where(np.abs(dx_g) > GRADIENT_EPS, dx_g, 1.0)
    dy_safe = np.where(np.abs(dy_g) > GRADIENT_EPS, dy_g, 1.0)
    slope_pct = 100.0 * np.hypot(dz_dx / dx_safe, dz_dy / dy_safe)
    mask = (x_grid**2 + y_grid**2) <= radius_m**2
    if not np.any(mask):
        mask = np.ones_like(z_grid, dtype=bool)
    z_in, s_in = z_grid[mask], slope_pct[mask]
    h_min, h_max = float(np.min(z_in)), float(np.max(z_in))
    return {
        "height_min_m": round(h_min, 4),
        "height_max_m": round(h_max, 4),
        "relief_m": round(h_max - h_min, 4),
        "mean_slope_pct": round(float(np.mean(s_in)), 4),
        "max_slope_pct": round(float(np.max(s_in)), 4),
    }


def _load_or_new_dxf(dxf_raw: Any, piece_dir: Path, archdraw: Any) -> Any:
    if not dxf_raw:
        return archdraw.new_drawing()
    ezdxf = importlib.import_module("ezdxf")
    p = Path(str(dxf_raw))
    doc = ezdxf.readfile(str(p if p.is_absolute() else piece_dir / p))
    if int(doc.header.get("$INSUNITS", 0) or 0) == 0:
        doc.units = 6
        doc.header["$MEASUREMENT"] = 1
    archdraw.ensure_layers(doc)
    return doc


def _contour_assets(
    name: str, props: dict[str, Any], params: Mapping[str, Any]
) -> list[dict[str, Any]]:
    inputs = [str(Path(str(params["dxf"])))] if params.get("dxf") else []
    files = [
        (f"{name}.dxf", "image/vnd.dxf"),
        (f"{name}.obj", "model/obj"),
        (f"{name}.json", "application/json"),
    ]
    return [
        {
            "file": f,
            "name": name,
            "kind": "cad",
            "mime": m,
            "properties": dict(props),
            "params": dict(params),
            "seed": None,
            "inputs": inputs,
        }
        for f, m in files
    ]


def run_contours(
    params: Mapping[str, Any], out_dir: Path, piece_dir: Path, archdraw: Any
) -> dict[str, Any]:
    """Execute ``terrain.contours`` and return tool + asset records."""
    np = importlib.import_module("numpy")
    lat, lon = float(params["lat"]), float(params["lon"])
    radius_m, interval_m = (
        float(params.get("radius-m", 120.0)),
        float(params.get("interval-m", 1.0)),
    )
    smooth, min_relief_m = bool(params.get("smooth", True)), float(params.get("min-relief-m", 5.0))
    resample_raw = params.get("resample-m")
    resample_m = float(resample_raw) if resample_raw is not None else None
    name = str(params["name"])

    lons_1d, lats_1d, elev, tiles = _download_window((lat, lon), radius_m)
    crs_code, utm_zone, fwd, _inv = _projection_transformer(lat, lon, params.get("epsg"))
    off_x, off_y = fwd.transform(lon, lat)
    lon_2d, lat_2d = np.meshgrid(lons_1d, lats_1d)
    ux, uy = fwd.transform(lon_2d, lat_2d)
    x_all = np.asarray(ux, dtype=np.float64) - float(off_x)
    y_all = np.asarray(uy, dtype=np.float64) - float(off_y)
    z_raw_all = np.asarray(elev, dtype=np.float64)
    z_work_all = _smooth3x3(z_raw_all) if smooth else z_raw_all
    row_m = np.abs(y_all.mean(axis=1)) <= radius_m + 1e-6
    col_m = np.abs(x_all.mean(axis=0)) <= radius_m + 1e-6
    ix = (
        np.ix_(row_m, col_m)
        if int(row_m.sum()) >= MIN_GRID_DIM and int(col_m.sum()) >= MIN_GRID_DIM
        else None
    )
    x_grid, y_grid = (x_all[ix], y_all[ix]) if ix else (x_all, y_all)
    z_raw_grid = z_raw_all[ix] if ix else z_raw_all
    z_work_grid = z_work_all[ix] if ix else z_work_all
    h_centre, metrics = (
        _interp_centre(x_grid, y_grid, z_raw_grid),
        _site_metrics(x_grid, y_grid, z_raw_grid, radius_m),
    )
    if resample_m is not None:
        x_work, y_work, z_work = _resample_bilinear(x_grid, y_grid, z_work_grid, resample_m)
    else:
        x_work, y_work, z_work = x_grid, y_grid, z_work_grid
    obj_datum_m = _interp_centre(x_work, y_work, z_work)
    warnings = [APPROX_WARNING]
    if metrics["relief_m"] < min_relief_m:
        warnings.append(
            f"Nearly flat site: relief is {metrics['relief_m']:.2f} m inside a "
            f"{radius_m:g} m radius (mean slope {metrics['mean_slope_pct']:.2f}%), "
            f"below min-relief-m ({min_relief_m:g} m)."
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = out_dir / name
    doc = _load_or_new_dxf(params.get("dxf"), piece_dir, archdraw)
    _draw_contours(doc, x_work, y_work, z_work, params)
    doc.saveas(str(stem.with_suffix(".dxf")))
    v_count, t_count = _write_obj(stem.with_suffix(".obj"), x_work, y_work, z_work - obj_datum_m)
    payload: dict[str, Any] = {
        "centre": {"lat": lat, "lon": lon},
        "crs": crs_code,
        "utm_zone": utm_zone,
        "offset_m": {"easting": round(float(off_x), 4), "northing": round(float(off_y), 4)},
        "tiles": tiles,
        "access_date": datetime.now(UTC).date().isoformat(),
        "radius_m": radius_m,
        "interval_m": interval_m,
        "resample_m": resample_m,
        "height_centre_m": round(h_centre, 4),
        "obj_datum_m": round(obj_datum_m, 4),
        **metrics,
        "grid_shape": [int(z_work.shape[0]), int(z_work.shape[1])],
        "vertex_count": v_count,
        "triangle_count": t_count,
        "attribution": ATTRIBUTION,
        "warnings": warnings,
    }
    stem.with_suffix(".json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    props = {
        "crs": crs_code,
        "utm_zone": utm_zone,
        "relief_m": metrics["relief_m"],
        "mean_slope_pct": metrics["mean_slope_pct"],
        "tiles": tiles,
        "attribution": ATTRIBUTION,
        "warnings": warnings,
    }
    return {
        "tool": {"name": "Copernicus DEM + ezdxf", "version": "0.3.1"},
        "assets": _contour_assets(name, props, params),
    }
