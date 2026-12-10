"""Tests for ``cad.extrude``: regions, openings, windows, verify and assets.

Every probe runs inside ``packages/cad/.venv`` so Shapely, Mapbox Earcut,
ezdxf and Matplotlib are the package's pinned tools; the pytest process only
launches those scripts and asserts on their JSON.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tomllib
import types
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "cad"
PYTHON = PACKAGE / ".venv" / "bin" / "python"
EXAMPLES = PACKAGE / "examples"

requires_cad_env = pytest.mark.skipif(
    not PYTHON.exists(),
    reason="sync the package env with `uv sync --project packages/cad`",
)
PARTITION_PARTS = 2
WINDOW_PARTS = 2
VOLUME_REL_TOL = 0.001
PALETTE_SIZE = 6
BOX_FRONT_TRIS = 6
TWO_LAYER_FRONT_TRIS = 12
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

PROBE = r"""
import json
import sys
from pathlib import Path

import archdraw
import extrude
import extrude_check
import occlab

out = Path(sys.argv[1])
piece = Path(sys.argv[2])
params = {params!r}
result = {{"ok": True}}
try:
{setup}
    stem = out / params["name"]
    tool = {{"name": "mapbox-earcut", "version": "2.1.0"}}
    assets = extrude.run_extrude(params, out, piece, tool)
    result["assets"] = [asset["file"] for asset in assets["assets"]]
    obj = stem.with_suffix(".obj")
    result["verify"] = extrude_check.verify_obj(params, obj, piece)
    result["mtl"] = extrude_check.verify_mtl(params, stem.with_suffix(".mtl"))
    result["facts"] = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8"))
    preview, images = extrude_check.preview_obj(None, obj)
    result["preview"] = preview
    result["preview_images"] = images
    png = stem.with_suffix(".view.png")
    from matplotlib import image as mpimg

    result["png_size"] = [int(dim) for dim in mpimg.imread(str(png)).shape[:2]][::-1]
    lines = obj.read_text(encoding="utf-8").splitlines()
    faces = [index for index, line in enumerate(lines) if line.startswith("f ")]
    if faces:
        broken = out / (params["name"] + "-broken.obj")
        broken.write_text("\n".join(lines[: faces[0]] + lines[faces[0] + 1 :]) + "\n")
        result["verify_broken"] = extrude_check.verify_obj(params, broken, piece)
    stretched = out / (params["name"] + "-stretched.obj")
    stretched_lines = []
    for line in lines:
        parts = line.split()
        if parts and parts[0] == "v":
            parts[3] = str(float(parts[3]) * 2)
            line = " ".join(parts)
        stretched_lines.append(line)
    stretched.write_text("\n".join(stretched_lines) + "\n")
    result["verify_stretched"] = extrude_check.verify_obj(params, stretched, piece)
except Exception as exc:
    result = {{"ok": False, "error": f"{{type(exc).__name__}}: {{exc}}"}}
print(json.dumps(result, sort_keys=True))
"""


def _probe(
    tmp_path: Path, setup: str, params: dict[str, Any], piece: Path | None = None
) -> dict[str, Any]:
    """Run one extrude probe in the package environment and return its JSON."""
    piece_dir = piece or (tmp_path / "piece")
    piece_dir.mkdir(parents=True, exist_ok=True)
    script = tmp_path / "probe.py"
    script.write_text(PROBE.format(params=params, setup=setup), encoding="utf-8")
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(ROOT / "lib"), str(PACKAGE)]),
    }
    proc = subprocess.run(
        [str(PYTHON), "-u", str(script), str(tmp_path / "out"), str(piece_dir)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload.get("ok") is True, payload.get("error")
    return payload


def _drawing(setup: str) -> str:
    """Wrap entity code in a metres DXF on the layer standard."""
    body = (
        "piece.mkdir(parents=True, exist_ok=True)\n"
        "doc = archdraw.new_drawing()\n"
        "msp = doc.modelspace()\n" + setup + "\ndoc.saveas(piece / 'plan.dxf')\n"
    )
    return "".join(f"    {line}\n" for line in body.splitlines())


def _rect(msp: str, layer: str, x0: float, y0: float, x1: float, y1: float) -> str:
    """One closed wall polyline rectangle on a standard layer."""
    return (
        f"{msp}.add_lwpolyline("
        f"[({x0}, {y0}), ({x1}, {y0}), ({x1}, {y1}), ({x0}, {y1})], "
        f"close=True, dxfattribs={{'layer': {layer!r}}})\n"
    )


@requires_cad_env
def test_partition_inside_wall_inner_ring_is_solid(tmp_path: Path) -> None:
    """Outer + inner + partition depths 0/1/2 leave wall ring plus partition."""
    setup = _drawing(
        _rect("msp", "A-MUROS", 0, 0, 4, 4)
        + _rect("msp", "A-MUROS", 1, 1, 3, 3)
        + _rect("msp", "A-MUROS", 1.5, 1.5, 2.5, 2.5)
    )
    result = _probe(
        tmp_path,
        setup,
        {"dxf": "plan.dxf", "name": "part", "levels": [{"layer": "A-MUROS", "z0": 0, "z1": 2}]},
    )
    layer = result["facts"]["layers"][0]
    assert layer["polygons"] == PARTITION_PARTS
    assert layer["area_m2"] == pytest.approx(13.0)
    assert layer["volume_m3"] == pytest.approx(26.0)
    assert result["verify"]["passed"] is True


@requires_cad_env
def test_overlapping_wall_segments_become_one_solid(tmp_path: Path) -> None:
    """Two overlapping rectangles union before the depth rule: one polygon."""
    setup = _drawing(_rect("msp", "A-MUROS", 0, 0, 2, 2) + _rect("msp", "A-MUROS", 1, 1, 3, 3))
    result = _probe(
        tmp_path,
        setup,
        {"dxf": "plan.dxf", "name": "union", "levels": [{"layer": "A-MUROS", "z0": 0, "z1": 1}]},
    )
    layer = result["facts"]["layers"][0]
    assert layer["polygons"] == 1
    assert layer["area_m2"] == pytest.approx(7.0)
    assert layer["volume_m3"] == pytest.approx(7.0)
    assert result["verify"]["passed"] is True


@requires_cad_env
def test_opening_builds_three_slabs_and_unused_opening_warns(tmp_path: Path) -> None:
    """Sill/head split the wall prism; an opening off every wall is ignored."""
    setup = _drawing(
        _rect("msp", "A-MUROS", 0, 0, 4, 4)
        + _rect("msp", "A-MUROS", 1, 1, 3, 3)
        + _rect("msp", "A-PUERTAS", 1.5, 0, 2.5, 1)
        + _rect("msp", "A-VENTANAS", 10, 10, 11, 11)
        + _rect("msp", "A-VENTANAS", 4, 1, 5, 2)
        + _rect("msp", "A-MUROS-BAJOS", 5, 0, 6, 1)
    )
    params = {
        "dxf": "plan.dxf",
        "name": "open",
        "levels": [
            {"layer": "A-MUROS", "z0": 0, "z1": 3},
            {"layer": "A-MUROS-BAJOS", "z0": 0, "z1": 3},
        ],
        "openings": [
            {"layer": "A-PUERTAS", "sill": 0.5, "head": 2.0},
            {"layer": "A-VENTANAS", "sill": 1.0, "head": 2.0},
            {"layer": "A-VOID", "sill": 0.5, "head": 1.5},
        ],
    }
    result = _probe(tmp_path, setup, params)
    facts = result["facts"]
    assert facts["layers"][0]["volume_m3"] == pytest.approx(34.5)
    unaffected = result["verify"]["metrics"]["layers"]["A-MUROS-BAJOS"]
    assert unaffected["expected_volume_m3"] == pytest.approx(3.0)
    assert any("overlaps no wall" in warning for warning in facts["warnings"])
    assert any(
        "A-VOID" in warning and "no valid closed polylines" in warning
        for warning in facts["warnings"]
    )
    z_values = {round(vertex[2], 6) for vertex in _obj_vertices(tmp_path / "out" / "open.obj")}
    assert {0.5, 2.0} <= z_values
    assert result["verify"]["passed"] is True


def _obj_vertices(path: Path) -> list[tuple[float, float, float]]:
    """Parse OBJ vertex rows for height assertions."""
    vertices = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if parts and parts[0] == "v":
            vertices.append((float(parts[1]), float(parts[2]), float(parts[3])))
    return vertices


@requires_cad_env
def test_window_levels_give_polygons_different_heights(tmp_path: Path) -> None:
    """First matching window wins: one square is 2 m, the default is 4 m."""
    setup = _drawing(_rect("msp", "A-MUROS", 0, 0, 1, 1) + _rect("msp", "A-MUROS", 3, 3, 4, 4))
    params = {
        "dxf": "plan.dxf",
        "name": "windows",
        "levels": [
            {"layer": "A-MUROS", "z0": 0, "z1": 4},
            {"layer": "A-MUROS", "z0": 0, "z1": 2, "window": [0, 0, 2, 2]},
        ],
    }
    result = _probe(tmp_path, setup, params)
    layer = result["facts"]["layers"][0]
    assert layer["polygons"] == WINDOW_PARTS
    assert layer["volume_m3"] == pytest.approx(6.0)
    assert result["facts"]["bbox_m"] == [4.0, 4.0, 4.0]
    assert result["verify"]["passed"] is True


@requires_cad_env
def test_ignored_open_non_polyline_and_degenerate_entities_are_counted(tmp_path: Path) -> None:
    """Unusable entities on the requested wall layer are counted in warnings."""
    setup = _drawing(
        _rect("msp", "A-MUROS", 0, 0, 1, 1) + "msp.add_lwpolyline([(2, 0), (3, 0)], close=False, "
        "dxfattribs={'layer': 'A-MUROS'})\n"
        + "msp.add_circle((4, 0), 0.5, dxfattribs={'layer': 'A-MUROS'})\n"
        + "msp.add_lwpolyline([(5, 0), (6, 0), (5, 0)], close=True, "
        "dxfattribs={'layer': 'A-MUROS'})\n"
    )
    result = _probe(
        tmp_path,
        setup,
        {"dxf": "plan.dxf", "name": "ignored", "levels": [{"layer": "A-MUROS", "z0": 0, "z1": 1}]},
    )
    assert any(
        "ignored 3 open, non-polyline or degenerate entities" in warning
        for warning in result["facts"]["warnings"]
    )


@requires_cad_env
def test_verify_fails_on_a_mesh_with_a_missing_face(tmp_path: Path) -> None:
    """Deleting one OBJ face leaves an open edge and fails verify by layer."""
    setup = _drawing(_rect("msp", "A-MUROS", 0, 0, 1, 1))
    result = _probe(
        tmp_path,
        setup,
        {"dxf": "plan.dxf", "name": "box", "levels": [{"layer": "A-MUROS", "z0": 0, "z1": 1}]},
    )
    assert result["verify"]["passed"] is True
    broken = result["verify_broken"]
    assert broken["passed"] is False
    assert broken["metrics"]["layers"]["A-MUROS"]["open_edges"] > 0


@requires_cad_env
@pytest.mark.parametrize(
    "params",
    [
        {"dxf": "plan.dxf", "name": "bad", "levels": [{"layer": "A-MUROS", "z0": 2, "z1": 1}]},
        {
            "dxf": "plan.dxf",
            "name": "bad",
            "levels": [{"layer": "A-MUROS", "z0": 0, "z1": 1}],
            "openings": [{"layer": "A-PUERTAS", "sill": 2, "head": 1}],
        },
    ],
)
def test_refusals_for_inverted_level_and_opening(tmp_path: Path, params: dict[str, Any]) -> None:
    """z1 <= z0 and head <= sill are refused before any mesh is built."""
    setup = _drawing(_rect("msp", "A-MUROS", 0, 0, 1, 1))
    script = tmp_path / "refuse.py"
    script.write_text(
        PROBE.format(params=params, setup=setup).replace(
            'result = {"ok": True}', 'result = {"ok": True}'
        ),
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "lib"), str(PACKAGE)])}
    proc = subprocess.run(
        [str(PYTHON), "-u", str(script), str(tmp_path / "out"), str(tmp_path / "piece")],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["ok"] is False
    assert "must exceed" in payload["error"]


@requires_cad_env
def test_unknown_insunits_is_refused(tmp_path: Path) -> None:
    """A drawing with unknown $INSUNITS cannot be extruded."""
    setup = _drawing(_rect("msp", "A-MUROS", 0, 0, 1, 1) + "doc.header['$INSUNITS'] = 0\n")
    params = {
        "dxf": "plan.dxf",
        "name": "units",
        "levels": [{"layer": "A-MUROS", "z0": 0, "z1": 1}],
    }
    script = tmp_path / "units.py"
    script.write_text(PROBE.format(params=params, setup=setup), encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "lib"), str(PACKAGE)])}
    proc = subprocess.run(
        [str(PYTHON), "-u", str(script), str(tmp_path / "out"), str(tmp_path / "piece")],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["ok"] is False
    assert "$INSUNITS" in payload["error"]


@requires_cad_env
def test_assets_json_obj_mtl_preview_and_1200px_png(tmp_path: Path) -> None:
    """The four outputs land together; facts, materials, preview and PNG check."""
    setup = _drawing(_rect("msp", "A-MUROS", 0, 0, 2, 1))
    result = _probe(
        tmp_path,
        setup,
        {"dxf": "plan.dxf", "name": "assets", "levels": [{"layer": "A-MUROS", "z0": 0, "z1": 2}]},
    )
    assert result["assets"] == ["assets.obj", "assets.mtl", "assets.json", "assets.view.png"]
    assert result["facts"]["units"] == "m"
    assert result["facts"]["layers"][0]["volume_m3"] == pytest.approx(4.0)
    assert result["mtl"]["passed"] is True
    assert result["verify_stretched"]["passed"] is False
    assert (
        result["verify_stretched"]["metrics"]["layers"]["A-MUROS"]["volume_diff_rel"]
        > VOLUME_REL_TOL
    )
    assert result["png_size"] == [1200, 900]
    assert result["preview"]["kind"] == "cad"
    assert result["preview"]["extrude"]["name"] == "assets"
    assert result["preview_images"] == ["assets.view.png"]


@requires_cad_env
def test_extrude_demo_piece_verifies(tmp_path: Path) -> None:
    """The bundled plan-layers DXF extrudes the door/window demo cleanly."""
    piece_text = tomllib.loads((EXAMPLES / "extrude-demo.toml").read_text(encoding="utf-8"))
    params = dict(piece_text["inputs"])
    script = tmp_path / "demo.py"
    script.write_text(PROBE.format(params=params, setup="    pass\n"), encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "lib"), str(PACKAGE)])}
    proc = subprocess.run(
        [str(PYTHON), "-u", str(script), str(tmp_path / "out"), str(EXAMPLES)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["ok"] is True, payload.get("error")
    assert payload["verify"]["passed"] is True
    assert payload["facts"]["total_volume_m3"] == pytest.approx(7.6365)


def _load_extrude_view() -> Any:
    """Import ``packages/cad/extrude_view.py`` directly without the cad venv."""
    spec = importlib.util.spec_from_file_location("extrude_view", PACKAGE / "extrude_view.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _BoxBuilder:
    """Minimal closed unit-box mesh (8 vertices, 12 outward triangles)."""

    def __init__(self, offset: float = 0.0) -> None:
        o, hi = offset, offset + 1.0
        self.vertices = [
            (o, o, 0.0),
            (hi, o, 0.0),
            (hi, hi, 0.0),
            (o, hi, 0.0),
            (o, o, 1.0),
            (hi, o, 1.0),
            (hi, hi, 1.0),
            (o, hi, 1.0),
        ]
        self.faces = [
            (0, 3, 2),
            (0, 2, 1),
            (4, 5, 6),
            (4, 6, 7),
            (0, 1, 5),
            (0, 5, 4),
            (3, 7, 6),
            (3, 6, 2),
            (0, 4, 7),
            (0, 7, 3),
            (1, 2, 6),
            (1, 6, 5),
        ]

    def bounds(self) -> tuple[float, float, float, float, float, float]:
        xs = [v[0] for v in self.vertices]
        ys = [v[1] for v in self.vertices]
        zs = [v[2] for v in self.vertices]
        return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))


def _stub_matplotlib(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, list[Any]]:
    """Stub matplotlib modules for ``render_view`` and capture axes instances."""
    created_axes: list[Any] = []

    class FakePoly3DCollection:
        def __init__(self, polygons: list[Any], **kwargs: Any) -> None:
            self.polygons = polygons
            self.kwargs = kwargs

    class FakeAxes:
        def __init__(self) -> None:
            self.collections: list[Any] = []
            self.view_kwargs: dict[str, Any] = {}

        def add_collection3d(self, collection: Any) -> None:
            self.collections.append(collection)

        def set_xlim(self, *_args: Any) -> None:
            pass

        def set_ylim(self, *_args: Any) -> None:
            pass

        def set_zlim(self, *_args: Any) -> None:
            pass

        def set_box_aspect(self, *_args: Any) -> None:
            pass

        def view_init(self, **kwargs: Any) -> None:
            self.view_kwargs = kwargs

        def set_axis_off(self) -> None:
            pass

        def set_title(self, _title: str) -> None:
            pass

    class FakeFigure:
        def add_subplot(self, **_kwargs: Any) -> FakeAxes:
            ax = FakeAxes()
            created_axes.append(ax)
            return ax

        def savefig(self, path: Path, **_kwargs: Any) -> None:
            Path(path).write_bytes(PNG_MAGIC + b"\x00\x00\x00\rIHDR")

    mpl = types.ModuleType("matplotlib")
    mpl.use = lambda *_args, **_kwargs: None  # type: ignore[attr-defined]
    pyplot = types.ModuleType("matplotlib.pyplot")
    pyplot.figure = lambda **_kwargs: FakeFigure()  # type: ignore[attr-defined]
    pyplot.close = lambda _fig: None  # type: ignore[attr-defined]
    art3d = types.ModuleType("mpl_toolkits.mplot3d.art3d")
    art3d.Poly3DCollection = FakePoly3DCollection  # type: ignore[attr-defined]
    for mod_name, mod in (
        ("matplotlib", mpl),
        ("matplotlib.pyplot", pyplot),
        ("mpl_toolkits", types.ModuleType("mpl_toolkits")),
        ("mpl_toolkits.mplot3d", types.ModuleType("mpl_toolkits.mplot3d")),
        ("mpl_toolkits.mplot3d.art3d", art3d),
    ):
        monkeypatch.setitem(sys.modules, mod_name, mod)
    return FakePoly3DCollection, created_axes


def test_view_grey_cull_single_collection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """View uses grey clay palette, culls back faces and sorts one Poly3DCollection."""
    extrude_view = _load_extrude_view()
    assert len(extrude_view.LAYER_COLORS) == PALETTE_SIZE
    assert len(set(extrude_view.LAYER_COLORS)) == PALETTE_SIZE
    assert all(r == g == b for r, g, b in extrude_view.LAYER_COLORS)

    box_a = _BoxBuilder(0.0)
    box_b = _BoxBuilder(2.0)
    view_dir = extrude_view._view_dir()
    polygons, colours = extrude_view._layer_polygons(box_a, extrude_view.LAYER_COLORS[0])
    assert len(polygons) == BOX_FRONT_TRIS
    assert len(colours) == BOX_FRONT_TRIS
    assert all(
        sum(n * v for n, v in zip(extrude_view._cross(tri), view_dir, strict=True)) > 0.0
        for tri in polygons
    )

    fake_poly3d, axes = _stub_matplotlib(monkeypatch)
    out_png = tmp_path / "clay.view.png"
    extrude_view.render_view(
        {"A-MUROS": ("A-MUROS", box_a), "A-COL": ("A-COL", box_b)},
        out_png,
        "clay",
    )
    assert len(axes) == 1
    ax = axes[0]
    assert len(ax.collections) == 1
    collection = ax.collections[0]
    assert isinstance(collection, fake_poly3d)
    assert len(collection.polygons) == TWO_LAYER_FRONT_TRIS
    assert collection.kwargs["zsort"] == "average"
    assert collection.kwargs["edgecolors"] == "none"
    assert collection.kwargs["linewidths"] == 0.0
    assert collection.kwargs["antialiaseds"] is False
    assert all(r == g == b for r, g, b in collection.kwargs["facecolors"])
    assert out_png.exists()
    assert out_png.stat().st_size > 0
    assert out_png.read_bytes().startswith(PNG_MAGIC)
