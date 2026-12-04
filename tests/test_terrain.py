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


def test_manifest_and_skill_contract() -> None:
    manifest = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
    assert manifest["version"] == "0.1.0"
    assert manifest["facet"] == "cad"
    assert manifest["uses"] == ["archdraw"]
    assert manifest["requirements"]["gpu"] is False
    assert manifest["requirements"]["ram_gb"] == RAM_GB
    assert manifest["requirements"]["disk_gb"] == DISK_GB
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
