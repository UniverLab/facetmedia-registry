"""Tests for ``packages/terrain``: tile URLs, contours, mesh, parcel, verify, and doctor.

No network and no GPU: pure unit checks run directly, while runner/geometry
probes execute inside ``packages/terrain/.venv`` against a stub SDK and a
synthetic elevation grid.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import tomllib
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "terrain"
RUNNER = PACKAGE / "runner.py"
PYTHON = PACKAGE / ".venv" / "bin" / "python"
CAD_SCHEMA = json.loads((ROOT / "schemas" / "preview" / "cad.schema.json").read_text())
GENERIC_SCHEMA = json.loads((ROOT / "schemas" / "preview" / "generic.schema.json").read_text())

RAM_GB = 2
DISK_GB = 1
RETRY_SLEEPS = 2
FOUR_TILES = 4
GRID_VERTS = 81
GRID_FACES = 128
LW_SMALL_SCALE = 13
LW_LARGE_SCALE = 18
INDEX_EVERY = 5
PARCEL_SIDES = 4
PARCEL_AREA_MIN = 3000.0
PARCEL_AREA_MAX = 3200.0
FLAT_WARNINGS_COUNT = 2

requires_terrain_env = pytest.mark.skipif(
    not PYTHON.exists(), reason="sync the package env with `uv sync --project packages/terrain`"
)

STUB_SDK = """
import json
import sys
from pathlib import Path

class Request:
    def __init__(self, data):
        self.verb = str(data.get("verb", ""))
        self.capability = str(data.get("capability", ""))
        self.depth = str(data.get("depth", "quick"))
        self.inputs = dict(data.get("inputs") or {})
        self.out_dir = Path(str(data.get("out_dir", "")))
        self.piece_dir = Path(str(data.get("piece_dir", "")))
        self.assets = [Path(str(item)) for item in data.get("assets") or []]

    @classmethod
    def from_file(cls, path):
        return cls(json.loads(Path(path).read_text()))

class Runner:
    def __init__(self):
        self._verbs = {}

    def verb(self, name):
        def register(fn):
            self._verbs[name] = fn
            return fn
        return register

    def run(self, argv):
        verb, *rest = argv
        values = {rest[i]: rest[i + 1] for i in range(0, len(rest), 2)}
        result = self._verbs[verb](Request.from_file(values["--input"]))
        Path(values["--result"]).write_text(json.dumps(result))
        return 0

    def main(self):
        raise SystemExit(self.run(sys.argv[1:]))
"""


def _load_contours() -> Any:
    spec = importlib.util.spec_from_file_location("terrain_contours", PACKAGE / "contours.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_probe(tmp_path: Path, script_body: str) -> dict[str, Any]:
    sdk_dir = tmp_path / "sdk"
    sdk_dir.mkdir(exist_ok=True)
    (sdk_dir / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    probe = tmp_path / "probe.py"
    probe.write_text(script_body, encoding="utf-8")
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(sdk_dir), str(ROOT / "lib"), str(PACKAGE)]),
    }
    proc = subprocess.run(
        [str(PYTHON), "-u", str(probe), str(tmp_path)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + "\n" + proc.stdout
    return json.loads(proc.stdout.strip().splitlines()[-1])


EXPECTED_EPSG_MIN = 1024
EXPECTED_EPSG_MAX = 32767
EXPECTED_RESAMPLE_MIN = 0.5
EXPECTED_RESAMPLE_MAX = 30
RAW_MIN_HEIGHT = 998.5
RAW_MAX_HEIGHT = 1004.5
RAW_RELIEF_M = 6.0
RAW_CENTRE_MIN = 1004.0
RESAMPLE_CELL_M = 5.0
DATUM_DIFF_MIN = 0.5
OBJ_ORIGIN_TOL = 1e-3
RECT_9377_AREA_M2 = 440.0
RECT_9377_TOL = 0.05


def test_manifest_and_skill_contract() -> None:
    manifest = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
    assert manifest["version"] == "0.3.2"
    assert manifest["facet"] == "cad"
    assert manifest["uses"] == ["archdraw"]
    assert manifest["requirements"]["gpu"] is False
    assert manifest["requirements"]["ram_gb"] == RAM_GB
    assert manifest["requirements"]["disk_gb"] == DISK_GB
    for cap in ("contours", "parcel"):
        epsg_input = manifest["capabilities"][cap]["inputs"]["epsg"]
        assert epsg_input["type"] == "integer"
        assert epsg_input["min"] == EXPECTED_EPSG_MIN
        assert epsg_input["max"] == EXPECTED_EPSG_MAX
        assert "required" not in epsg_input
    resample_input = manifest["capabilities"]["contours"]["inputs"]["resample-m"]
    assert resample_input["type"] == "number"
    assert resample_input["min"] == EXPECTED_RESAMPLE_MIN
    assert resample_input["max"] == EXPECTED_RESAMPLE_MAX
    assert "required" not in resample_input
    assert "scipy" not in (PACKAGE / "uv.lock").read_text(encoding="utf-8").lower()
    skill = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
    assert "terrain.contours" in skill and "terrain.parcel" in skill
    assert "WorldDEM-30" in skill and "topographic survey" in skill


@pytest.mark.parametrize(
    ("lat", "lon", "expected_tag"),
    [
        (6.2442, -75.5812, "N06_00_W076_00"),
        (-34.6, -58.4, "S35_00_W059_00"),
        (-33.8, 151.2, "S34_00_E151_00"),
        (35.6, 139.7, "N35_00_E139_00"),
    ],
)
def test_build_tile_url_all_hemispheres(lat: float, lon: float, expected_tag: str) -> None:
    mod = _load_contours()
    url = mod._build_tile_url(lat, lon)
    expected = (
        f"https://copernicus-dem-30m.s3.amazonaws.com/"
        f"Copernicus_DSM_COG_10_{expected_tag}_DEM/"
        f"Copernicus_DSM_COG_10_{expected_tag}_DEM.tif"
    )
    assert url == expected


def test_download_failed_raises_with_url_and_status() -> None:
    mod = _load_contours()
    fake_rio = mock.MagicMock()
    fake_rio.open.side_effect = OSError("HTTP response code: 404")
    fake_rio.Env.return_value.__enter__ = mock.MagicMock(return_value=None)
    fake_rio.Env.return_value.__exit__ = mock.MagicMock(return_value=False)

    def _fake_import(name: str) -> Any:
        if name == "numpy":
            return mock.MagicMock()
        if name == "rasterio":
            return fake_rio
        if name == "rasterio.windows":
            return mock.MagicMock()
        raise ImportError(name)

    with (
        mock.patch.object(mod.importlib, "import_module", side_effect=_fake_import),
        mock.patch.object(mod.time, "sleep") as sleep_mock,
        pytest.raises(mod.DownloadFailedError) as exc_info,
    ):
        mod._read_tile_window("https://example.test/N06_00_W076_00.tif", (-76.0, 6.0, -75.9, 6.1))
    msg = str(exc_info.value)
    assert "download_failed" in msg
    assert "https://example.test/N06_00_W076_00.tif" in msg
    assert "404" in msg
    assert sleep_mock.call_count == RETRY_SLEEPS


@requires_terrain_env
def test_tile_edge_requests_four_tiles_and_smooth3x3(tmp_path: Path) -> None:
    code = """
import json
from unittest import mock
import numpy as np
from rasterio.transform import from_origin
import contours

seen = []
def fake_read(url, bounds):
    seen.append(url)
    arr = np.full((6, 6), 100.0, dtype=np.float64)
    return arr, from_origin(bounds[0], bounds[3], 0.0003, 0.0003)

with mock.patch.object(contours, "_read_tile_window", side_effect=fake_read):
    _lons, _lats, _elev, tiles = contours._download_window((6.0001, -76.0001), 120.0)

raw = np.zeros((5, 5), dtype=np.float64)
raw[2, 2] = 9.0
smoothed = contours._smooth3x3(raw)
print(json.dumps({
    "tiles": tiles,
    "seen_count": len(seen),
    "center_smooth": float(smoothed[2, 2]),
}))
"""
    res = _run_probe(tmp_path, code)
    assert res["seen_count"] == FOUR_TILES
    assert len(res["tiles"]) == FOUR_TILES
    assert res["center_smooth"] == pytest.approx(1.0)


CONTOURS_PROBE = """
import json, sys
from pathlib import Path
from unittest import mock
import ezdxf, numpy as np
import archdraw, checks, contours

root = Path(sys.argv[1])
def make_grid(centre, radius_m, relief=12.0):
    lat, lon = centre
    _z, fwd, inv = contours._utm_transformer(lat, lon)
    cx, cy = fwd.transform(lon, lat)
    xs_m = np.linspace(-radius_m - 30.0, radius_m + 30.0, 11)
    ys_m = np.linspace(-radius_m - 30.0, radius_m + 30.0, 11)
    lons, _ = inv.transform(cx + xs_m, np.full_like(xs_m, cy))
    _, lats = inv.transform(np.full_like(ys_m, cx), cy + ys_m)
    xg, yg = np.meshgrid(xs_m, ys_m)
    z = 1000.0 + relief * (xg + radius_m) / (2.0 * radius_m)
    return np.asarray(lons), np.asarray(lats), z, ["Copernicus_DSM_COG_10_N06_00_W076_00_DEM"]

def run_case(tag, extra):
    out = root / tag
    params = {
        "lat": 6.2442, "lon": -75.5812, "radius-m": 120.0, "interval-m": 1.0,
        "index-every": 5, "scale": 1000, "smooth": False, "min-relief-m": 5.0,
        "name": tag, **extra,
    }
    relief = 1.0 if tag == "flat" else 12.0
    patch_fn = lambda c, r: make_grid(c, r, relief)
    with mock.patch.object(contours, "_download_window", side_effect=patch_fn):
        res = contours.run_contours(params, out, out, archdraw)
    doc = ezdxf.readfile(str(out / f"{tag}.dxf"))
    msp = doc.modelspace()
    elevs = {
        "master": [
            float(e.dxf.elevation)
            for e in msp if e.dxftype() == "LWPOLYLINE" and e.dxf.layer == "C-TOPO-MAESTRAS"
        ],
        "inter": [
            float(e.dxf.elevation)
            for e in msp if e.dxftype() == "LWPOLYLINE" and e.dxf.layer == "C-TOPO-CURVAS"
        ],
    }
    labels = [
        (e.dxf.text, float(e.dxf.height))
        for e in msp if e.dxftype() == "TEXT" and e.dxf.layer == "C-TOPO-COTAS"
    ]
    obj_lines = (out / f"{tag}.obj").read_text().splitlines()
    verts = [ln for ln in obj_lines if ln.startswith("v ")]
    faces = [ln for ln in obj_lines if ln.startswith("f ")]
    vns = [[float(x) for x in ln.split()[1:]] for ln in obj_lines if ln.startswith("vn ")]
    meta = json.loads((out / f"{tag}.json").read_text())
    verdicts = {
        ext: checks.verify_asset(params, out / f"{tag}.{ext}", "terrain.contours")["passed"]
        for ext in ("dxf", "obj", "json")
    }
    return {
        "elevs": elevs, "labels": labels,
        "curvas_lw": doc.layers.get("C-TOPO-CURVAS").dxf.lineweight,
        "verts": len(verts), "faces": len(faces),
        "all_vn_up": all(vn[2] > 0 for vn in vns),
        "meta": meta, "receipt_warnings": res["assets"][0]["properties"]["warnings"],
        "verdicts": verdicts, "out": str(out),
    }

c1000 = run_case("s1000", {"scale": 1000, "label-intermediates": False})
c500 = run_case("s500", {"scale": 500, "label-intermediates": True})
c250 = run_case("s250", {"scale": 250})
cflat = run_case("flat", {"scale": 1000})

bad_out = Path(c1000["out"])
bad_dxf = bad_out / "bad.dxf"
d = ezdxf.readfile(str(bad_out / "s1000.dxf"))
d.modelspace().add_lwpolyline(
    [(0, 0), (10, 0)], dxfattribs={"layer": "C-TOPO-CURVAS", "elevation": 1000.3}
)
d.saveas(str(bad_dxf))
v_cfg = {"interval-m": 1.0, "index-every": 5}
bad_dxf_ok = checks.verify_asset(v_cfg, bad_dxf, "terrain.contours")["passed"]

bad_obj = bad_out / "s1000.obj"
bad_obj.write_text("\\n".join(bad_obj.read_text().splitlines()[2:]) + "\\n")
bad_obj_ok = checks.verify_asset(v_cfg, bad_obj, "terrain.contours")["passed"]

bad_json = bad_out / "s1000.json"
m = json.loads(bad_json.read_text())
m["attribution"] = "wrong"
bad_json.write_text(json.dumps(m))
bad_json_ok = checks.verify_asset(v_cfg, bad_json, "terrain.contours")["passed"]

preview_data, _imgs = checks.preview_asset(bad_out, bad_out / "s1000.dxf")
preview_obj, _ = checks.preview_asset(bad_out, bad_out / "s1000.obj")
preview_json, _ = checks.preview_asset(bad_out, bad_out / "s1000.json")

print(json.dumps({
    "c1000": c1000, "c500": c500, "c250": c250, "cflat": cflat,
    "bad": {"dxf": bad_dxf_ok, "obj": bad_obj_ok, "json": bad_json_ok},
    "preview": preview_data,
    "preview_obj": preview_obj,
    "preview_json": preview_json,
    "preview_png_exists": (bad_out / "s1000.png").is_file(),
}))
"""


@requires_terrain_env
def test_contours_layers_labels_scales_mesh_and_verify(tmp_path: Path) -> None:
    res = _run_probe(tmp_path, CONTOURS_PROBE)
    c1000, c500, c250, cflat = res["c1000"], res["c500"], res["c250"], res["cflat"]
    assert c1000["elevs"]["master"]
    assert all(e % INDEX_EVERY == 0 for e in c1000["elevs"]["master"])
    assert c1000["elevs"]["inter"]
    assert all(e % 1 == 0 and e % INDEX_EVERY != 0 for e in c1000["elevs"]["inter"])
    assert all(float(lbl) % INDEX_EVERY == 0 for lbl, _h in c1000["labels"])
    assert all(h == pytest.approx(2.0) for _lbl, h in c1000["labels"])
    assert len(c500["labels"]) > len(c1000["labels"])
    assert any(float(lbl) % INDEX_EVERY != 0 for lbl, _h in c500["labels"])
    assert all(h == pytest.approx(1.0) for _lbl, h in c500["labels"])
    assert c1000["curvas_lw"] == LW_LARGE_SCALE
    assert c500["curvas_lw"] == LW_LARGE_SCALE
    assert c250["curvas_lw"] == LW_SMALL_SCALE
    assert c1000["verts"] == GRID_VERTS and c1000["faces"] == GRID_FACES
    assert c1000["all_vn_up"] is True
    assert "WorldDEM-30" in c1000["meta"]["attribution"]
    assert len(c1000["meta"]["warnings"]) == 1 and len(c1000["receipt_warnings"]) == 1
    assert len(cflat["meta"]["warnings"]) == FLAT_WARNINGS_COUNT
    assert "nearly flat" in cflat["meta"]["warnings"][1].lower()
    assert str(cflat["meta"]["relief_m"]) in cflat["meta"]["warnings"][1]
    assert all(c1000["verdicts"].values())
    assert res["bad"] == {"dxf": False, "obj": False, "json": False}
    assert set(CAD_SCHEMA["required"]) <= set(res["preview"])
    assert res["preview"]["kind"] == "cad" and res["preview_png_exists"] is True
    for preview in (res["preview_obj"], res["preview_json"]):
        assert set(GENERIC_SCHEMA["required"]) <= set(preview)
        assert preview["kind"] == "text" and isinstance(preview["fields"], dict)


@requires_terrain_env
def test_parcel_points_kml_geojson_and_origin_alignment(tmp_path: Path) -> None:
    code = """
import json, sys
from pathlib import Path
from unittest import mock
import numpy as np
import archdraw, checks, contours, parcel

root = Path(sys.argv[1])
pts = [
    {"lat": 6.2440, "lon": -75.5815},
    {"lat": 6.2440, "lon": -75.5810},
    {"lat": 6.2445, "lon": -75.5810},
    {"lat": 6.2445, "lon": -75.5815},
]
kml_path = root / "lot.kml"
kml_coords = " ".join(f"{p['lon']},{p['lat']},0" for p in [*pts, pts[0]])
kml_path.write_text(
    '<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2">'
    '<Document><Placemark><Polygon><outerBoundaryIs><LinearRing>'
    f'<coordinates>{kml_coords}</coordinates>'
    '</LinearRing></outerBoundaryIs></Polygon></Placemark></Document></kml>'
)
gj_path = root / "lot.geojson"
gj_coords = [[p["lon"], p["lat"]] for p in [*pts, pts[0]]]
gj_path.write_text(json.dumps({
    "type": "FeatureCollection",
    "features": [{"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [gj_coords]}}],
}))

parcel.run_parcel({"points": pts, "name": "pts"}, root / "pts", root, archdraw)
parcel.run_parcel({"kml": str(kml_path), "name": "kml"}, root / "kml", root, archdraw)
parcel.run_parcel({"geojson": str(gj_path), "name": "gj"}, root / "gj", root, archdraw)

m_pts = json.loads((root / "pts" / "pts.json").read_text())
m_kml = json.loads((root / "kml" / "kml.json").read_text())
m_gj = json.loads((root / "gj" / "gj.json").read_text())
v_pts = checks.verify_asset({}, root / "pts" / "pts.dxf", "terrain.parcel")["passed"]
v_pts_j = checks.verify_asset({}, root / "pts" / "pts.json", "terrain.parcel")["passed"]

def fake_grid(centre, radius_m):
    lat, lon = centre
    _z, fwd, inv = contours._utm_transformer(lat, lon)
    cx, cy = fwd.transform(lon, lat)
    xs, ys = np.linspace(-radius_m, radius_m, 5), np.linspace(-radius_m, radius_m, 5)
    lons, _ = inv.transform(cx + xs, np.full_like(xs, cy))
    _, lats = inv.transform(np.full_like(ys, cx), cy + ys)
    xg, _yg = np.meshgrid(xs, ys)
    return np.asarray(lons), np.asarray(lats), 1000.0 + 0.05 * xg, ["N06_00_W076_00"]

site_out = root / "site"
c_params = {
    "lat": 6.2442, "lon": -75.5812, "radius-m": 120.0,
    "interval-m": 1.0, "smooth": False, "name": "site",
}
with mock.patch.object(contours, "_download_window", side_effect=fake_grid):
    contours.run_contours(c_params, site_out, site_out, archdraw)
parcel.run_parcel(
    {
        "points": pts,
        "origin": {"lat": 6.2442, "lon": -75.5812},
        "dxf": str(site_out / "site.dxf"),
        "name": "site-lot",
    },
    site_out, site_out, archdraw,
)
m_site = json.loads((site_out / "site.json").read_text())
m_lot = json.loads((site_out / "site-lot.json").read_text())
combined_dxf = site_out / "site-lot.dxf"
comb_parcel_ok = checks.verify_asset({}, combined_dxf, "terrain.parcel")["passed"]
comb_contours_ok = checks.verify_asset(c_params, combined_dxf, "terrain.contours")["passed"]

print(json.dumps({
    "m_pts": m_pts, "m_kml": m_kml, "m_gj": m_gj,
    "v_pts": v_pts, "v_pts_j": v_pts_j,
    "m_site_offset": m_site["offset_m"], "m_lot_offset": m_lot["offset_m"],
    "m_lot_vertices": m_lot["vertices_m"], "m_pts_vertices": m_pts["vertices_m"],
    "comb_parcel_ok": comb_parcel_ok, "comb_contours_ok": comb_contours_ok,
}))
"""
    res = _run_probe(tmp_path, code)
    assert res["m_pts"]["area_m2"] == pytest.approx(res["m_kml"]["area_m2"], rel=1e-4)
    assert res["m_pts"]["area_m2"] == pytest.approx(res["m_gj"]["area_m2"], rel=1e-4)
    assert res["m_pts"]["sides_m"] == res["m_kml"]["sides_m"] == res["m_gj"]["sides_m"]
    assert PARCEL_AREA_MIN < res["m_pts"]["area_m2"] < PARCEL_AREA_MAX
    assert len(res["m_pts"]["sides_m"]) == PARCEL_SIDES
    assert res["v_pts"] is True and res["v_pts_j"] is True
    assert res["m_lot_offset"] == res["m_site_offset"]
    assert res["m_lot_vertices"] != res["m_pts_vertices"]
    assert res["comb_parcel_ok"] is True and res["comb_contours_ok"] is True


@requires_terrain_env
def test_runner_doctor_full_passes(tmp_path: Path) -> None:
    sdk_dir = tmp_path / "sdk"
    sdk_dir.mkdir(exist_ok=True)
    (sdk_dir / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    req_file = tmp_path / "doctor_in.json"
    res_file = tmp_path / "doctor_out.json"
    req_file.write_text(json.dumps({"verb": "doctor", "depth": "full"}), encoding="utf-8")
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(sdk_dir), str(ROOT / "lib"), str(PACKAGE)]),
    }
    proc = subprocess.run(
        [
            str(PYTHON),
            "-u",
            str(RUNNER),
            "doctor",
            "--input",
            str(req_file),
            "--result",
            str(res_file),
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    checks_out = json.loads(res_file.read_text(encoding="utf-8"))["checks"]
    assert all(c["ok"] is True for c in checks_out), checks_out


@requires_terrain_env
def test_runner_verbs_dispatch_parcel(tmp_path: Path) -> None:
    sdk_dir = tmp_path / "sdk"
    sdk_dir.mkdir(exist_ok=True)
    (sdk_dir / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    out_dir = tmp_path / "out"
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(sdk_dir), str(ROOT / "lib"), str(PACKAGE)]),
    }
    pts = [
        {"lat": 6.2440, "lon": -75.5815},
        {"lat": 6.2440, "lon": -75.5810},
        {"lat": 6.2445, "lon": -75.5810},
        {"lat": 6.2445, "lon": -75.5815},
    ]
    for verb, payload in (
        (
            "run",
            {
                "verb": "run",
                "capability": "terrain.parcel",
                "inputs": {"points": pts, "name": "lot"},
                "out_dir": str(out_dir),
                "piece_dir": str(tmp_path),
            },
        ),
        (
            "verify",
            {
                "verb": "verify",
                "capability": "terrain.parcel",
                "inputs": {"points": pts, "name": "lot"},
                "assets": [str(out_dir / "lot.dxf"), str(out_dir / "lot.json")],
            },
        ),
        (
            "preview",
            {
                "verb": "preview",
                "capability": "terrain.parcel",
                "assets": [str(out_dir / "lot.dxf")],
                "out_dir": str(out_dir),
            },
        ),
    ):
        req_f, res_f = tmp_path / f"{verb}_in.json", tmp_path / f"{verb}_out.json"
        req_f.write_text(json.dumps(payload), encoding="utf-8")
        proc = subprocess.run(
            [str(PYTHON), "-u", str(RUNNER), verb, "--input", str(req_f), "--result", str(res_f)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
    verify_res = json.loads((tmp_path / "verify_out.json").read_text(encoding="utf-8"))
    assert all(a["passed"] for a in verify_res["assets"])
    assert (out_dir / "lot.dxf.preview.json").is_file()
    assert (out_dir / "lot.png").is_file()


GEOJSON_CRS_AND_BOUNDS_PROBE = """
import json, sys
from pathlib import Path
import pyproj
from shapely.geometry import Polygon
import archdraw, parcel

root = Path(sys.argv[1])
pts = [
    {"lat": 6.2440, "lon": -75.5815},
    {"lat": 6.2440, "lon": -75.5810},
    {"lat": 6.2445, "lon": -75.5810},
    {"lat": 6.2445, "lon": -75.5815},
]
to_9377 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:9377", always_xy=True)
ring_9377 = [list(to_9377.transform(p["lon"], p["lat"])) for p in [*pts, pts[0]]]
expected_9377_area = round(float(Polygon(ring_9377[:-1]).area), 4)

gj_9377 = root / "lot9377.geojson"
gj_9377.write_text(json.dumps({
    "type": "FeatureCollection",
    "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::9377"}},
    "features": [{"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring_9377]}}],
}))
parcel.run_parcel({"points": pts, "name": "pts-wgs"}, root / "pts", root, archdraw)
parcel.run_parcel({"geojson": str(gj_9377), "name": "gj-utm"}, root / "gj_utm", root, archdraw)
parcel.run_parcel(
    {"geojson": str(gj_9377), "epsg": 9377, "name": "gj-9377"},
    root / "gj_9377",
    root,
    archdraw,
)

m_pts = json.loads((root / "pts" / "pts-wgs.json").read_text())
m_gj_utm = json.loads((root / "gj_utm" / "gj-utm.json").read_text())
m_gj_9377 = json.loads((root / "gj_9377" / "gj-9377.json").read_text())

no_crs = root / "no_crs.geojson"
no_crs.write_text(json.dumps({
    "type": "Polygon",
    "coordinates": [ring_9377],
}))
no_crs_err = None
try:
    parcel.run_parcel({"geojson": str(no_crs), "name": "bad-nocrs"}, root / "bad1", root, archdraw)
except Exception as exc:
    no_crs_err = {"type": type(exc).__name__, "msg": str(exc)}

bad_crs = root / "bad_crs.geojson"
bad_crs.write_text(json.dumps({
    "type": "Polygon",
    "crs": {"type": "name", "properties": {"name": "EPSG:999999"}},
    "coordinates": [ring_9377],
}))
bad_crs_err = None
try:
    parcel.run_parcel({"geojson": str(bad_crs), "name": "bad-crs"}, root / "bad2", root, archdraw)
except Exception as exc:
    bad_crs_err = {"type": type(exc).__name__, "msg": str(exc)}

bad_pts_err = None
try:
    parcel.run_parcel(
        {"points": [{"lat": 689400.0, "lon": 4714500.0}, *pts[1:]], "name": "bad-pts"},
        root / "bad3",
        root,
        archdraw,
    )
except Exception as exc:
    bad_pts_err = {"type": type(exc).__name__, "msg": str(exc)}

print(json.dumps({
    "m_pts_area": m_pts["area_m2"],
    "m_gj_utm_crs": m_gj_utm["crs"],
    "m_gj_utm_area": m_gj_utm["area_m2"],
    "m_gj_9377_area": m_gj_9377["area_m2"],
    "expected_9377_area": expected_9377_area,
    "no_crs_err": no_crs_err,
    "bad_crs_err": bad_crs_err,
    "bad_pts_err": bad_pts_err,
}))
"""


@requires_terrain_env
def test_parcel_geojson_crs_reprojection_and_wgs84_bounds(tmp_path: Path) -> None:
    res = _run_probe(tmp_path, GEOJSON_CRS_AND_BOUNDS_PROBE)
    assert res["m_gj_utm_crs"] == "EPSG:9377"
    assert res["m_gj_utm_area"] == pytest.approx(res["expected_9377_area"], abs=1e-3)
    assert res["m_gj_9377_area"] == pytest.approx(res["expected_9377_area"], abs=1e-3)
    assert res["no_crs_err"] is not None
    assert res["no_crs_err"]["type"] == "ValueError"
    assert "outside WGS 84" in res["no_crs_err"]["msg"]
    assert "crs" in res["no_crs_err"]["msg"]
    assert res["bad_crs_err"] is not None
    assert res["bad_crs_err"]["type"] == "ValueError"
    assert "bad_crs.geojson" in res["bad_crs_err"]["msg"]
    assert res["bad_pts_err"] is not None
    assert res["bad_pts_err"]["type"] == "ValueError"
    assert "outside WGS 84" in res["bad_pts_err"]["msg"]


EPSG_9377_PROJECTION_PROBE = """
import json, sys
from pathlib import Path
from unittest import mock
import numpy as np
import pyproj
from shapely.geometry import Polygon
import archdraw, checks, contours, parcel

root = Path(sys.argv[1])
lat, lon = 6.2442, -75.5812
crs_def, zone_def, _fwd, _inv = contours._projection_transformer(lat, lon)
crs_9377, zone_9377, _fwd2, _inv2 = contours._projection_transformer(lat, lon, 9377)

errors = {}
for label, bad_epsg in (("geographic", 4326), ("unknown", 99999)):
    try:
        contours._projection_transformer(lat, lon, bad_epsg)
    except Exception as exc:
        errors[label] = {"type": type(exc).__name__, "msg": str(exc)}

pts = [
    {"lat": 6.2440, "lon": -75.5815},
    {"lat": 6.2440, "lon": -75.5810},
    {"lat": 6.2445, "lon": -75.5810},
    {"lat": 6.2445, "lon": -75.5815},
]
to_9377 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:9377", always_xy=True)
raw_xy = [to_9377.transform(p["lon"], p["lat"]) for p in pts]
centroid = Polygon(raw_xy).centroid
exp_verts = [[round(x - centroid.x, 4), round(y - centroid.y, 4)] for x, y in raw_xy]
exp_area = round(float(Polygon(raw_xy).area), 4)

p_default = parcel.run_parcel({"points": pts, "name": "lot-def"}, root / "pdef", root, archdraw)
p_9377 = parcel.run_parcel(
    {"points": pts, "epsg": 9377, "name": "lot-9377"}, root / "p9377", root, archdraw
)
m_p_def = json.loads((root / "pdef" / "lot-def.json").read_text())
m_p_9377 = json.loads((root / "p9377" / "lot-9377.json").read_text())
p_verdicts = [
    checks.verify_asset({}, root / "p9377" / f"lot-9377.{ext}", "terrain.parcel")["passed"]
    for ext in ("dxf", "json")
]

def fake_grid(centre, radius_m):
    c_lat, c_lon = centre
    _z, fwd, inv = contours._utm_transformer(c_lat, c_lon)
    cx, cy = fwd.transform(c_lon, c_lat)
    xs = np.linspace(-radius_m - 30.0, radius_m + 30.0, 9)
    ys = np.linspace(-radius_m - 30.0, radius_m + 30.0, 9)
    lons, _ = inv.transform(cx + xs, np.full_like(xs, cy))
    _, lats = inv.transform(np.full_like(ys, cx), cy + ys)
    xg, _yg = np.meshgrid(xs, ys)
    return np.asarray(lons), np.asarray(lats), 1000.0 + 0.05 * xg, ["N06_00_W076_00"]

c_params = {
    "lat": lat, "lon": lon, "radius-m": 120.0, "interval-m": 1.0,
    "smooth": False, "epsg": 9377, "name": "site-9377",
}
with mock.patch.object(contours, "_download_window", side_effect=fake_grid):
    c_9377 = contours.run_contours(c_params, root / "c9377", root / "c9377", archdraw)
m_c_9377 = json.loads((root / "c9377" / "site-9377.json").read_text())
c_verdicts = [
    checks.verify_asset(c_params, root / "c9377" / f"site-9377.{ext}", "terrain.contours")["passed"]
    for ext in ("dxf", "obj", "json")
]
exp_off_x, exp_off_y = to_9377.transform(lon, lat)

print(json.dumps({
    "default_pair": [crs_def, zone_def],
    "pair_9377": [crs_9377, zone_9377],
    "errors": errors,
    "p_def_meta": {"crs": m_p_def["crs"], "utm_zone": m_p_def["utm_zone"]},
    "p_def_props": p_default["assets"][0]["properties"],
    "p_9377_ver": p_9377["tool"]["version"],
    "p_9377_props": p_9377["assets"][0]["properties"],
    "p_9377_meta": m_p_9377,
    "exp_verts": exp_verts,
    "exp_area": exp_area,
    "exp_p_offset": {"easting": round(centroid.x, 4), "northing": round(centroid.y, 4)},
    "p_verdicts": p_verdicts,
    "c_9377_ver": c_9377["tool"]["version"],
    "c_9377_props": c_9377["assets"][0]["properties"],
    "c_9377_meta": {
        "crs": m_c_9377["crs"],
        "utm_zone": m_c_9377["utm_zone"],
        "offset_m": m_c_9377["offset_m"],
    },
    "exp_c_offset": {"easting": round(exp_off_x, 4), "northing": round(exp_off_y, 4)},
    "c_verdicts": c_verdicts,
}))
"""


@requires_terrain_env
def test_optional_epsg_projection_for_parcel_and_contours(tmp_path: Path) -> None:
    res = _run_probe(tmp_path, EPSG_9377_PROJECTION_PROBE)
    assert res["default_pair"] == ["EPSG:32618", "18N"]
    assert res["pair_9377"] == ["EPSG:9377", "EPSG:9377"]
    assert res["errors"]["geographic"]["type"] == "ValueError"
    assert res["errors"]["unknown"]["type"] == "ValueError"
    assert res["p_def_meta"] == {"crs": "EPSG:32618", "utm_zone": "18N"}
    assert res["p_def_props"]["crs"] == "EPSG:32618"
    assert res["p_9377_ver"] == "0.3.2"
    assert res["p_9377_props"]["crs"] == "EPSG:9377"
    assert res["p_9377_props"]["utm_zone"] == "EPSG:9377"
    assert res["p_9377_meta"]["crs"] == "EPSG:9377"
    assert res["p_9377_meta"]["utm_zone"] == "EPSG:9377"
    assert res["p_9377_meta"]["area_m2"] == pytest.approx(res["exp_area"], abs=1e-4)
    assert res["p_9377_meta"]["vertices_m"] == res["exp_verts"]
    assert res["p_9377_meta"]["offset_m"] == res["exp_p_offset"]
    assert all(res["p_verdicts"])
    assert res["c_9377_ver"] == "0.3.1"
    assert res["c_9377_props"]["crs"] == "EPSG:9377"
    assert res["c_9377_props"]["utm_zone"] == "EPSG:9377"
    assert res["c_9377_meta"]["crs"] == "EPSG:9377"
    assert res["c_9377_meta"]["utm_zone"] == "EPSG:9377"
    assert res["c_9377_meta"]["offset_m"] == res["exp_c_offset"]
    assert all(res["c_verdicts"])


RAW_METRICS_PROBE = """
import json, sys
from pathlib import Path
from unittest import mock
import numpy as np
import archdraw, contours

root = Path(sys.argv[1])
def make_spike_grid(centre, radius_m):
    lat, lon = centre
    _z, fwd, inv = contours._utm_transformer(lat, lon)
    cx, cy = fwd.transform(lon, lat)
    xs_m = np.linspace(-radius_m - 30.0, radius_m + 30.0, 11)
    ys_m = np.linspace(-radius_m - 30.0, radius_m + 30.0, 11)
    lons, _ = inv.transform(cx + xs_m, np.full_like(xs_m, cy))
    _, lats = inv.transform(np.full_like(ys_m, cx), cy + ys_m)
    z = np.full((11, 11), 1000.0, dtype=np.float64)
    z[5, 5] = 1004.5
    z[5, 6] = 998.5
    return np.asarray(lons), np.asarray(lats), z, ["Copernicus_DSM_COG_10_N06_00_W076_00_DEM"]

def run_case(tag, min_relief_m, smooth=True):
    out = root / tag
    params = {
        "lat": 6.2442, "lon": -75.5812, "radius-m": 120.0, "interval-m": 1.0,
        "smooth": smooth, "min-relief-m": min_relief_m, "name": tag,
    }
    with mock.patch.object(contours, "_download_window", side_effect=make_spike_grid):
        res = contours.run_contours(params, out, out, archdraw)
    meta = json.loads((out / f"{tag}.json").read_text())
    return {"meta": meta, "props": res["assets"][0]["properties"]}

raw_ref = run_case("raw_ref", 5.0, smooth=False)
above = run_case("above", 5.0, smooth=True)
below = run_case("below", 7.0, smooth=True)
print(json.dumps({"raw_ref": raw_ref, "above": above, "below": below}))
"""


@requires_terrain_env
def test_contours_raw_metrics_and_warning_with_smoothing(tmp_path: Path) -> None:
    res = _run_probe(tmp_path, RAW_METRICS_PROBE)
    raw_meta = res["raw_ref"]["meta"]
    above_meta = res["above"]["meta"]
    below_meta = res["below"]["meta"]
    assert above_meta["height_min_m"] == raw_meta["height_min_m"] == pytest.approx(RAW_MIN_HEIGHT)
    assert above_meta["height_max_m"] == raw_meta["height_max_m"] == pytest.approx(RAW_MAX_HEIGHT)
    assert above_meta["height_centre_m"] == raw_meta["height_centre_m"]
    assert above_meta["height_centre_m"] > RAW_CENTRE_MIN
    assert above_meta["relief_m"] == raw_meta["relief_m"] == pytest.approx(RAW_RELIEF_M)
    assert above_meta["mean_slope_pct"] == raw_meta["mean_slope_pct"] > 0.0
    assert above_meta["max_slope_pct"] == raw_meta["max_slope_pct"] > above_meta["mean_slope_pct"]
    assert above_meta["resample_m"] is None
    assert len(above_meta["warnings"]) == 1
    assert len(res["above"]["props"]["warnings"]) == 1
    assert len(below_meta["warnings"]) == FLAT_WARNINGS_COUNT
    assert "6.00 m" in below_meta["warnings"][1]
    assert len(res["below"]["props"]["warnings"]) == FLAT_WARNINGS_COUNT


RESAMPLE_PROBE = """
import json, sys
from pathlib import Path
from unittest import mock
import ezdxf, numpy as np
import archdraw, checks, contours

root = Path(sys.argv[1])
def make_grid(centre, radius_m):
    lat, lon = centre
    _z, fwd, inv = contours._utm_transformer(lat, lon)
    cx, cy = fwd.transform(lon, lat)
    xs_m = np.linspace(-radius_m - 30.0, radius_m + 30.0, 11)
    ys_m = np.linspace(-radius_m - 30.0, radius_m + 30.0, 11)
    lons, _ = inv.transform(cx + xs_m, np.full_like(xs_m, cy))
    _, lats = inv.transform(np.full_like(ys_m, cx), cy + ys_m)
    xg, _yg = np.meshgrid(xs_m, ys_m)
    z = 1000.0 + 12.0 * (xg + radius_m) / (2.0 * radius_m)
    return np.asarray(lons), np.asarray(lats), z, ["Copernicus_DSM_COG_10_N06_00_W076_00_DEM"]

base_params = {
    "lat": 6.2442, "lon": -75.5812, "radius-m": 120.0, "interval-m": 1.0,
    "smooth": True, "name": "base",
}
res_params = {**base_params, "resample-m": 5.0, "name": "resampled"}
with mock.patch.object(contours, "_download_window", side_effect=make_grid):
    contours.run_contours(base_params, root / "base", root / "base", archdraw)
    contours.run_contours(res_params, root / "res", root / "res", archdraw)

base_meta = json.loads((root / "base" / "base.json").read_text())
res_dir = root / "res"
res_meta = json.loads((res_dir / "resampled.json").read_text())
verdicts = {
    ext: checks.verify_asset(res_params, res_dir / f"resampled.{ext}", "terrain.contours")["passed"]
    for ext in ("dxf", "obj", "json")
}
doc = ezdxf.readfile(str(res_dir / "resampled.dxf"))
contour_entities = [
    e for e in doc.modelspace()
    if e.dxftype() == "LWPOLYLINE" and e.dxf.layer in ("C-TOPO-CURVAS", "C-TOPO-MAESTRAS")
]
obj_lines = (res_dir / "resampled.obj").read_text().splitlines()
obj_verts = sum(1 for ln in obj_lines if ln.startswith("v "))
obj_faces = sum(1 for ln in obj_lines if ln.startswith("f "))

xg_lin, yg_lin = np.meshgrid(np.linspace(-30.0, 30.0, 3), np.linspace(-30.0, 30.0, 3))
z_lin = 2.0 * xg_lin + 3.0 * yg_lin + 100.0
xr, yr, zr = contours._resample_bilinear(xg_lin, yg_lin, z_lin, 5.0)
linear_max_err = float(np.max(np.abs(zr - (2.0 * xr + 3.0 * yr + 100.0))))

print(json.dumps({
    "base_shape": base_meta["grid_shape"],
    "base_resample": base_meta["resample_m"],
    "res_shape": res_meta["grid_shape"],
    "res_resample": res_meta["resample_m"],
    "res_vertex_count": res_meta["vertex_count"],
    "res_triangle_count": res_meta["triangle_count"],
    "obj_verts": obj_verts,
    "obj_faces": obj_faces,
    "contour_count": len(contour_entities),
    "files_exist": all((res_dir / f"resampled.{ext}").is_file() for ext in ("dxf", "obj", "json")),
    "verdicts": verdicts,
    "linear_max_err": linear_max_err,
}))
"""


@requires_terrain_env
def test_contours_bilinear_resample(tmp_path: Path) -> None:
    res = _run_probe(tmp_path, RESAMPLE_PROBE)
    assert res["base_resample"] is None
    assert res["res_resample"] == pytest.approx(RESAMPLE_CELL_M)
    assert res["res_shape"][0] > res["base_shape"][0]
    assert res["res_shape"][1] > res["base_shape"][1]
    assert res["res_vertex_count"] == res["res_shape"][0] * res["res_shape"][1]
    assert res["obj_verts"] == res["res_vertex_count"]
    assert res["obj_faces"] == res["res_triangle_count"]
    assert res["contour_count"] > 0
    assert res["files_exist"] is True
    assert all(res["verdicts"].values())
    assert res["linear_max_err"] == pytest.approx(0.0, abs=1e-9)


OBJ_DATUM_PROBE = """
import json, sys
from pathlib import Path
from unittest import mock
import numpy as np
import archdraw, checks, contours

root = Path(sys.argv[1])
def make_bump_grid(centre, radius_m):
    lat, lon = centre
    _z, fwd, inv = contours._utm_transformer(lat, lon)
    cx, cy = fwd.transform(lon, lat)
    xs_m = np.linspace(-radius_m - 30.0, radius_m + 30.0, 11)
    ys_m = np.linspace(-radius_m - 30.0, radius_m + 30.0, 11)
    lons, _ = inv.transform(cx + xs_m, np.full_like(xs_m, cy))
    _, lats = inv.transform(np.full_like(ys_m, cx), cy + ys_m)
    xg, _yg = np.meshgrid(xs_m, ys_m)
    z = 1000.0 + 0.02 * xg
    z[5, 5] += 9.0
    return np.asarray(lons), np.asarray(lats), z, ["Copernicus_DSM_COG_10_N06_00_W076_00_DEM"]

def run_case(tag, extra):
    out = root / tag
    params = {
        "lat": 6.2442, "lon": -75.5812, "radius-m": 120.0, "interval-m": 1.0,
        "smooth": True, "min-relief-m": 5.0, "name": tag, **extra,
    }
    with mock.patch.object(contours, "_download_window", side_effect=make_bump_grid):
        contours.run_contours(params, out, out, archdraw)
    meta = json.loads((out / f"{tag}.json").read_text())
    verts = [
        [float(p) for p in ln.split()[1:4]]
        for ln in (out / f"{tag}.obj").read_text().splitlines()
        if ln.startswith("v ")
    ]
    arr = np.asarray(verts, dtype=np.float64)
    ny, nx = meta["grid_shape"]
    vx = arr[:, 0].reshape(ny, nx)
    vy = arr[:, 1].reshape(ny, nx)
    vz = arr[:, 2].reshape(ny, nx)
    verdicts = {
        ext: checks.verify_asset(params, out / f"{tag}.{ext}", "terrain.contours")["passed"]
        for ext in ("dxf", "obj", "json")
    }
    return {
        "origin_z": float(contours._interp_centre(vx, vy, vz)),
        "height_centre_m": meta["height_centre_m"],
        "obj_datum_m": meta["obj_datum_m"],
        "verdicts": verdicts,
    }

print(json.dumps({
    "plain": run_case("plain", {}),
    "resampled": run_case("resampled", {"resample-m": 7.0}),
}))
"""


@requires_terrain_env
def test_contours_obj_datum_zeroed_at_origin(tmp_path: Path) -> None:
    res = _run_probe(tmp_path, OBJ_DATUM_PROBE)
    for case in ("plain", "resampled"):
        got = res[case]
        assert abs(got["origin_z"]) < OBJ_ORIGIN_TOL
        assert abs(got["height_centre_m"] - got["obj_datum_m"]) > DATUM_DIFF_MIN
        assert got["height_centre_m"] > got["obj_datum_m"]
        assert all(got["verdicts"].values())


GEOJSON_DECLARED_EPSG_PROBE = """
import json, sys
from pathlib import Path
import archdraw, checks, parcel

root = Path(sys.argv[1])
x0, y0 = 4714500.0, 2248500.0
ring = [
    [x0, y0],
    [x0 + 22.0, y0],
    [x0 + 22.0, y0 + 20.0],
    [x0, y0 + 20.0],
    [x0, y0],
]
gj_path = root / "lot9377_rect.geojson"
gj_path.write_text(json.dumps({
    "type": "FeatureCollection",
    "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::9377"}},
    "features": [{"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]}}],
}))

default_res = parcel.run_parcel(
    {"geojson": str(gj_path), "name": "lot-default"}, root / "def", root, archdraw
)
override_res = parcel.run_parcel(
    {"geojson": str(gj_path), "epsg": 32618, "name": "lot-utm"}, root / "utm", root, archdraw
)
m_default = json.loads((root / "def" / "lot-default.json").read_text())
m_override = json.loads((root / "utm" / "lot-utm.json").read_text())
v_default = [
    checks.verify_asset({}, root / "def" / f"lot-default.{ext}", "terrain.parcel")["passed"]
    for ext in ("dxf", "json")
]
v_override = [
    checks.verify_asset(
        {"epsg": 32618}, root / "utm" / f"lot-utm.{ext}", "terrain.parcel"
    )["passed"]
    for ext in ("dxf", "json")
]
print(json.dumps({
    "default_meta": m_default,
    "default_props": default_res["assets"][0]["properties"],
    "override_meta": m_override,
    "override_props": override_res["assets"][0]["properties"],
    "v_default": v_default,
    "v_override": v_override,
}))
"""


@requires_terrain_env
def test_parcel_geojson_declared_projected_crs_default_and_override(tmp_path: Path) -> None:
    res = _run_probe(tmp_path, GEOJSON_DECLARED_EPSG_PROBE)
    assert res["default_meta"]["crs"] == "EPSG:9377"
    assert res["default_meta"]["utm_zone"] == "EPSG:9377"
    assert res["default_props"]["crs"] == "EPSG:9377"
    assert res["default_meta"]["area_m2"] == pytest.approx(RECT_9377_AREA_M2, abs=RECT_9377_TOL)
    assert res["override_meta"]["crs"] == "EPSG:32618"
    assert res["override_meta"]["utm_zone"] == "EPSG:32618"
    assert res["override_props"]["crs"] == "EPSG:32618"
    assert all(res["v_default"])
    assert all(res["v_override"])
