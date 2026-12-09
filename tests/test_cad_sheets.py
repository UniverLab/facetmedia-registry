"""Tests for ``cad.sheets``: framing, scale refusal/fit, layer isolation, greying and verify."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import ezdxf
import pytest
from facetmedia import registry, schema
from facetmedia.contract import FacetError

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "cad"
RUNNER = PACKAGE / "runner.py"
EXAMPLES = PACKAGE / "examples"
PYTHON = PACKAGE / ".venv" / "bin" / "python"

sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(PACKAGE))

import archdraw  # noqa: E402
import sheets  # noqa: E402
import sheets_overlay  # noqa: E402

TWO_SHEETS = 2
ASKED_SCALE = 50
FIT_SCALE = 500
SCALE_750 = 750
SCALE_1000 = 1000
BAR_MIN_MM = 25.0
BAR_MAX_MM = 60.0
M_TO_MM = 1000.0
BASE_OVERLAY_PATCHES = 2
NORTH_BAR_OVERLAY_PATCHES = 6
EXPECTED_WALL_PATCHES = 2
EXPECTED_EJES_COLLECTIONS = 2
GREY_CHANNEL = 128.0 / 255.0
HIGH_RGB = 0.9
LOW_RGB = 0.1
RGB_TOL = 0.02
BLACK_MAX = 0.05
CHROMA_SPREAD = 0.05
MIN_COLOUR_PIXELS = 100


def _is_grey(rgb: list[float]) -> bool:
    return all(abs(channel - GREY_CHANNEL) < RGB_TOL for channel in rgb)


def _is_red(rgb: list[float]) -> bool:
    return rgb[0] > HIGH_RGB and rgb[1] < LOW_RGB and rgb[2] < LOW_RGB


def _is_black(rgb: list[float]) -> bool:
    return max(rgb) < BLACK_MAX


def _is_chromatic(rgb: list[float]) -> bool:
    return max(rgb) - min(rgb) > CHROMA_SPREAD


requires_cad_env = pytest.mark.skipif(
    not PYTHON.exists(),
    reason="sync the package env with `uv sync --project packages/cad`",
)

STUB_SDK = """
import json
import sys
from datetime import UTC, datetime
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
        def register(function):
            self._verbs[name] = function
            return function

        return register

    def run(self, argv):
        verb, *rest = argv
        values = {rest[index]: rest[index + 1] for index in range(0, len(rest), 2)}
        try:
            result = self._verbs[verb](Request.from_file(values["--input"]))
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        Path(values["--result"]).write_text(json.dumps(result))
        return 0

    def main(self):
        raise SystemExit(self.run(sys.argv[1:]))
"""


def _invoke_runner(
    tmp_path: Path,
    verb: str,
    *,
    inputs: dict[str, Any] | None = None,
    assets: list[Path] | None = None,
    expect_ok: bool = True,
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
    """Run ``packages/cad/runner.py`` inside ``packages/cad/.venv`` over the stub SDK."""
    sdk_dir = tmp_path / "sdk"
    sdk_dir.mkdir(exist_ok=True)
    (sdk_dir / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")

    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    req_file = tmp_path / f"{verb}_input.json"
    res_file = tmp_path / f"{verb}_result.json"
    req_file.write_text(
        json.dumps(
            {
                "protocol": 1,
                "verb": verb,
                "capability": "cad.sheets",
                "inputs": inputs or {},
                "out_dir": str(out_dir),
                "piece_dir": str(tmp_path),
                "assets": [str(path) for path in (assets or [])],
            }
        ),
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(sdk_dir), str(ROOT / "lib"), str(PACKAGE)]),
    }
    proc = subprocess.run(
        [str(PYTHON), "-u", str(RUNNER), verb, "--input", str(req_file), "--result", str(res_file)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    if expect_ok:
        assert proc.returncode == 0, proc.stderr
        return proc, json.loads(res_file.read_text(encoding="utf-8"))
    return proc, None


def _run_cad_python(tmp_path: Path, code: str) -> dict[str, Any]:
    """Execute a small probe snippet inside ``packages/cad/.venv`` and parse JSON stdout."""
    script = tmp_path / "probe.py"
    script.write_text(code, encoding="utf-8")
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(ROOT / "lib"), str(PACKAGE)]),
    }
    proc = subprocess.run(
        [str(PYTHON), "-u", str(script)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _sample_room_dxf(path: Path) -> str:
    """Write a small 5 x 4 m DXF with walls, an axis line and an off-state electrical line."""
    doc = archdraw.new_drawing()
    msp = doc.modelspace()
    archdraw.wall_rings(
        msp,
        [(0.0, 0.0), (5.0, 0.0), (5.0, 4.0), (0.0, 4.0)],
        0.15,
        closed=True,
        openings=[(2.0, 0.9)],
    )
    ext = msp.add_line((0.0, 2.0), (80.0, 2.0), dxfattribs={"layer": "A-EJES"})
    msp.add_line((0.0, 0.0), (150.0, 150.0), dxfattribs={"layer": "I-ELECTRICA"})
    doc.saveas(path)
    return str(ext.dxf.handle)


def test_manifest_defines_sheets_capability_and_schema_validates_demo() -> None:
    """cad.sheets is declared as document kind and validates examples/sheets-demo.toml."""
    reg = registry.load_registry(ROOT)
    cap = reg.capability("cad.sheets")
    assert cap.kind == "document"
    assert cap.viewer == "document"
    piece = tomllib.loads((EXAMPLES / "sheets-demo.toml").read_text(encoding="utf-8"))
    validated = schema.validate(cap, piece["inputs"], EXAMPLES)
    assert len(validated["sheets"]) == TWO_SHEETS
    assert validated["color"] == "mono"
    assert "color" not in validated["sheets"][0]
    assert validated["sheets"][0]["state"] == "architectural"
    assert validated["sheets"][1]["fit"] is True


def test_refusal_names_extending_layer_handle_needed_mm_and_largest_fit(tmp_path: Path) -> None:
    """Overflowing sheet at fixed scale is refused naming layer, handle, needed mm and fit."""
    dxf_path = tmp_path / "room.dxf"
    handle = _sample_room_dxf(dxf_path)
    doc = ezdxf.readfile(dxf_path)
    mm_per_unit = sheets.drawing_mm_per_unit(doc)
    raw_sheet = {
        "state": "architectural",
        "scale": 50,
        "paper": "A4",
        "orientation": "landscape",
        "title": "Planta",
    }
    with pytest.raises(ValueError) as exc_info:
        sheets._build_sheet_spec(1, raw_sheet, doc, mm_per_unit, archdraw.PLAN_STATES)
    message = str(exc_info.value)
    assert "A-EJES" in message
    assert handle in message
    assert "1601.5 x 83.0 mm" in message
    assert "1:500" in message


def test_fit_picks_largest_fitting_scale_and_ignores_off_state_layers(tmp_path: Path) -> None:
    """fit=True uses 1:500 on A4 even though I-ELECTRICA extends to 150 m (excluded by state)."""
    dxf_path = tmp_path / "room.dxf"
    _sample_room_dxf(dxf_path)
    doc = ezdxf.readfile(dxf_path)
    mm_per_unit = sheets.drawing_mm_per_unit(doc)
    raw_sheet = {
        "state": "architectural",
        "scale": 50,
        "paper": "A4",
        "orientation": "landscape",
        "title": "Planta",
        "fit": True,
    }
    spec = sheets._build_sheet_spec(1, raw_sheet, doc, mm_per_unit, archdraw.PLAN_STATES)
    assert spec.asked_scale == ASKED_SCALE
    assert spec.used_scale == FIT_SCALE
    assert spec.frame[2] == pytest.approx(80.0, abs=0.2)
    assert doc.layers.get("I-ELECTRICA").is_on() is False


def test_unknown_insunits_is_refused(tmp_path: Path) -> None:
    """A DXF with unset ($INSUNITS=0) or unknown units is refused."""
    doc = archdraw.new_drawing()
    archdraw.wall_rings(doc.modelspace(), [(0, 0), (5, 0), (5, 4), (0, 4)], 0.15, closed=True)
    doc.header["$INSUNITS"] = 0
    dxf_path = tmp_path / "unitless.dxf"
    doc.saveas(dxf_path)
    with pytest.raises(ValueError, match=r"\$INSUNITS"):
        sheets.drawing_mm_per_unit(ezdxf.readfile(dxf_path))


def test_sheet_requires_state_xor_layers() -> None:
    """Each sheet must name exactly one of state or layers."""
    with pytest.raises(ValueError, match="exactly one"):
        sheets.resolve_layers({"title": "Empty", "scale": 50}, archdraw.PLAN_STATES)
    with pytest.raises(ValueError, match="exactly one"):
        sheets.resolve_layers(
            {"state": "site", "layers": ["A-MUROS"], "title": "Both", "scale": 50},
            archdraw.PLAN_STATES,
        )


@requires_cad_env
def test_end_to_end_pdf_pages_sizes_and_fit_receipt(tmp_path: Path) -> None:
    """run + verify + preview produce exact PDF pages/sizes, 150 dpi PNGs and fit receipt."""
    dxf_path = tmp_path / "plan.dxf"
    doc = archdraw.new_drawing()
    msp = doc.modelspace()
    archdraw.wall_rings(msp, [(0, 0), (5, 0), (5, 4), (0, 4)], 0.15, closed=True)
    msp.add_line((0, 0), (80, 0), dxfattribs={"layer": "A-EJES"})
    doc.saveas(dxf_path)

    inputs = {
        "dxf": str(dxf_path),
        "name": "villa",
        "project": "Proyecto Demo",
        "sheets": [
            {
                "state": "architectural",
                "scale": 50,
                "paper": "A4",
                "orientation": "landscape",
                "title": "Planta ajustada",
                "code": "A-01",
                "fit": True,
            },
            {
                "layers": ["A-MUROS"],
                "scale": 50,
                "paper": "A3",
                "orientation": "portrait",
                "title": "Muros",
            },
        ],
    }
    _proc, run_res = _invoke_runner(tmp_path, "run", inputs=inputs)
    assert run_res is not None
    assert [asset["file"] for asset in run_res["assets"]] == [
        "villa.pdf",
        "villa-1.png",
        "villa-2.png",
    ]
    sheet1_props = run_res["assets"][0]["properties"]["sheets"][0]
    assert sheet1_props["scale_asked"] == ASKED_SCALE
    assert sheet1_props["scale_used"] == FIT_SCALE
    assert run_res["assets"][1]["properties"]["scale_asked"] == ASKED_SCALE
    assert run_res["assets"][1]["properties"]["scale_used"] == FIT_SCALE

    out_dir = tmp_path / "out"
    asset_paths = [out_dir / "villa.pdf", out_dir / "villa-1.png", out_dir / "villa-2.png"]
    _vproc, ver_res = _invoke_runner(tmp_path, "verify", inputs=inputs, assets=asset_paths)
    assert ver_res is not None
    assert all(item["passed"] for item in ver_res["assets"])
    pdf_verdict = ver_res["assets"][0]
    assert pdf_verdict["verifier"] == "pypdf"
    assert pdf_verdict["metrics"]["page_count"] == TWO_SHEETS
    assert pdf_verdict["metrics"]["pages_mm"][0] == pytest.approx([297.0, 210.0], abs=0.5)
    assert pdf_verdict["metrics"]["pages_mm"][1] == pytest.approx([297.0, 420.0], abs=0.5)

    _pproc, prev_res = _invoke_runner(
        tmp_path, "preview", inputs=inputs, assets=[out_dir / "villa.pdf"]
    )
    assert prev_res is not None
    preview_json = json.loads((out_dir / "villa.pdf.preview.json").read_text(encoding="utf-8"))
    assert preview_json["kind"] == "document"
    assert preview_json["page_count"] == TWO_SHEETS
    assert preview_json["pages"] == ["villa-1.png", "villa-2.png"]


@requires_cad_env
def test_render_dim_layers_off_state_and_no_north_arrow(tmp_path: Path) -> None:
    """Verify dim-layers greying, title independence, off-state exclusion and no C-NORTE arrow."""
    dxf_path = tmp_path / "colors.dxf"
    doc = archdraw.new_drawing()
    msp = doc.modelspace()
    archdraw.wall_rings(msp, [(0, 0), (5, 0), (5, 4), (0, 4)], 0.15, closed=True)
    msp.add_line((0, 2), (5, 2), dxfattribs={"layer": "A-EJES"})
    msp.add_line((0, 0), (50, 50), dxfattribs={"layer": "I-ELECTRICA"})
    # Unregistered layer outside doc.layers must still be excluded by state isolation.
    msp.add_line((0, 0), (30, 30), dxfattribs={"layer": "UNLISTED-OFF"})
    doc.saveas(dxf_path)

    probe = _run_cad_python(
        tmp_path,
        f"""
import json
import ezdxf
import matplotlib.colors as mcolors
import archdraw
import sheets

def artist_rgbs(ax):
    rgbs = []
    for line in ax.get_lines():
        rgbs.append(list(mcolors.to_rgb(line.get_color())))
    for patch in ax.patches:
        rgbs.append(list(mcolors.to_rgb(patch.get_edgecolor())))
    for col in ax.collections:
        for arr in (col.get_edgecolor(), col.get_facecolor()):
            for row in arr:
                rgbs.append([float(row[0]), float(row[1]), float(row[2])])
    return rgbs

def inspect_sheet(title, dim_layers):
    d = ezdxf.readfile({str(dxf_path)!r})
    mm = sheets.drawing_mm_per_unit(d)
    raw = {{
        "state": "architectural",
        "scale": 50,
        "paper": "A2",
        "orientation": "landscape",
        "title": title,
        "dim-layers": dim_layers,
        "color": "colour",
    }}
    spec = sheets._build_sheet_spec(1, raw, d, mm, archdraw.PLAN_STATES)
    fig = sheets.render_sheet_figure(ezdxf.readfile({str(dxf_path)!r}), spec, "Demo", mm)
    draw_ax = fig.axes[0]
    return {{
        "rgbs": artist_rgbs(draw_ax),
        "xlim": [float(v) for v in draw_ax.get_xlim()],
        "ylim": [float(v) for v in draw_ax.get_ylim()],
        "lines": len(draw_ax.get_lines()),
        "collections": len(draw_ax.collections),
        "patches": len(draw_ax.patches),
        "texts": [t.get_text() for t in draw_ax.texts],
        "title_texts": [t.get_text() for t in fig.axes[1].texts],
    }}

greyed = inspect_sheet("Planta", ["A-EJES"])
ungreyed = inspect_sheet("Planta fondo gris dim", [])
print(json.dumps({{"greyed": greyed, "ungreyed": ungreyed}}))
""",
    )
    greyed = probe["greyed"]
    ungreyed = probe["ungreyed"]
    assert any(_is_grey(c) for c in greyed["rgbs"])
    assert not any(_is_red(c) for c in greyed["rgbs"])
    assert any(_is_red(c) for c in ungreyed["rgbs"])
    assert not any(_is_grey(c) for c in ungreyed["rgbs"])
    assert greyed["xlim"][1] - greyed["xlim"][0] == pytest.approx(574.0 / 1000.0 * 50, abs=1e-4)
    assert greyed["ylim"][1] - greyed["ylim"][0] == pytest.approx(380.0 / 1000.0 * 50, abs=1e-4)
    # Only 2 wall ring polylines and A-EJES dashdot collections; no off-state lines/arrow.
    assert greyed["lines"] == 0
    assert greyed["collections"] == EXPECTED_EJES_COLLECTIONS
    assert greyed["patches"] == EXPECTED_WALL_PATCHES
    assert greyed["texts"] == []
    assert "Demo" in greyed["title_texts"]
    assert "1:50" in greyed["title_texts"]


def _probe_color_cases(
    tmp_path: Path, dxf_path: Path, cases: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Render color-mode cases in the cad venv; return spec color and artist rgbs."""
    result = _run_cad_python(
        tmp_path,
        f"""
import json
import ezdxf
import matplotlib.colors as mcolors
import archdraw
import sheets

CASES = {cases!r}
DXF = {str(dxf_path)!r}
doc_mm = sheets.drawing_mm_per_unit(ezdxf.readfile(DXF))
out = []
for case in CASES:
    doc = ezdxf.readfile(DXF)
    raw = {{
        "layers": case["layers"],
        "scale": 50,
        "paper": "A3",
        "orientation": "landscape",
        "title": "Probe",
        "dim-layers": case.get("dim_layers", []),
    }}
    if "color" in case:
        raw["color"] = case["color"]
    spec = sheets._build_sheet_spec(1, raw, doc, doc_mm, archdraw.PLAN_STATES)
    fig = sheets.render_sheet_figure(ezdxf.readfile(DXF), spec, "Demo", doc_mm)
    ax = fig.axes[0]
    rgbs = []
    for line in ax.get_lines():
        rgbs.append(list(mcolors.to_rgb(line.get_color())))
    for patch in ax.patches:
        rgbs.append(list(mcolors.to_rgb(patch.get_edgecolor())))
    for col in ax.collections:
        for arr in (col.get_edgecolor(), col.get_facecolor()):
            for row in arr:
                rgbs.append([float(row[0]), float(row[1]), float(row[2])])
    out.append({{"color": spec.color, "rgbs": rgbs}})
print(json.dumps(out))
""",
    )
    assert isinstance(result, list)
    return result


@requires_cad_env
def test_render_color_modes_mono_default_grey_and_override(tmp_path: Path) -> None:
    """Mono default blacks every layer, grey is greyscale, per-sheet colour overrides."""
    dxf_path = tmp_path / "modes.dxf"
    doc = archdraw.new_drawing()
    msp = doc.modelspace()
    archdraw.wall_rings(msp, [(0, 0), (5, 0), (5, 4), (0, 4)], 0.15, closed=True)
    msp.add_line((0, 2), (5, 2), dxfattribs={"layer": "A-EJES"})
    msp.add_line((0, 0), (5, 4), dxfattribs={"layer": "S-COLUMNAS"})
    msp.add_line((0, 4), (5, 0), dxfattribs={"layer": "L-VEGETACION"})
    doc.saveas(dxf_path)

    layers = ["A-EJES", "S-COLUMNAS", "L-VEGETACION", "A-MUROS"]
    mono = _probe_color_cases(tmp_path, dxf_path, [{"layers": [name]} for name in layers])
    for case in mono:
        assert case["color"] == "mono"
        assert len(case["rgbs"]) > 0
        assert all(_is_black(rgb) for rgb in case["rgbs"])
        assert not any(_is_chromatic(rgb) for rgb in case["rgbs"])

    dimmed = _probe_color_cases(
        tmp_path,
        dxf_path,
        [{"layers": ["A-EJES", "A-MUROS", "S-COLUMNAS"], "dim_layers": ["A-EJES"]}],
    )[0]
    assert dimmed["color"] == "mono"
    assert any(_is_grey(rgb) for rgb in dimmed["rgbs"])
    assert any(_is_black(rgb) for rgb in dimmed["rgbs"])
    assert not any(_is_chromatic(rgb) for rgb in dimmed["rgbs"])

    grey = _probe_color_cases(tmp_path, dxf_path, [{"layers": layers, "color": "grey"}])[0]
    assert grey["color"] == "grey"
    assert len(grey["rgbs"]) > 0
    assert all(
        abs(rgb[0] - rgb[1]) < RGB_TOL and abs(rgb[1] - rgb[2]) < RGB_TOL for rgb in grey["rgbs"]
    )
    shades = {tuple(round(channel, 2) for channel in rgb) for rgb in grey["rgbs"]}
    assert len(shades) > 1

    inputs = {
        "dxf": str(dxf_path),
        "name": "print-modes",
        "project": "Demo",
        "color": "mono",
        "sheets": [
            {
                "layers": ["A-MUROS", "A-EJES"],
                "scale": 50,
                "paper": "A3",
                "title": "Mono sheet",
            },
            {
                "layers": ["A-MUROS", "A-EJES"],
                "scale": 50,
                "paper": "A3",
                "title": "Colour sheet",
                "color": "colour",
            },
        ],
    }
    _proc, run_res = _invoke_runner(tmp_path, "run", inputs=inputs)
    assert run_res is not None
    receipt_sheets = run_res["assets"][0]["properties"]["sheets"]
    assert [entry["color"] for entry in receipt_sheets] == ["mono", "colour"]
    assert run_res["assets"][1]["properties"]["color"] == "mono"
    assert run_res["assets"][2]["properties"]["color"] == "colour"
    out_dir = tmp_path / "out"
    counts = _run_cad_python(
        tmp_path,
        f"""
import json
import matplotlib.image as mpimg

counts = []
for name in ["print-modes-1.png", "print-modes-2.png"]:
    pixels = mpimg.imread({str(out_dir)!r} + "/" + name)[..., :3]
    spread = pixels.max(axis=2) - pixels.min(axis=2)
    counts.append(int((spread > 0.05).sum()))
print(json.dumps(counts))
""",
    )
    assert counts[0] == 0
    assert counts[1] > MIN_COLOUR_PIXELS

    with pytest.raises(ValueError, match="color"):
        sheets._build_sheet_spec(
            1,
            {"layers": ["A-MUROS"], "scale": 50, "title": "Bad", "color": "sepia"},
            doc,
            sheets.drawing_mm_per_unit(doc),
            archdraw.PLAN_STATES,
        )
    proc_bad, _ = _invoke_runner(
        tmp_path, "run", inputs={**inputs, "color": "sepia"}, expect_ok=False
    )
    assert proc_bad.returncode != 0
    assert "color" in proc_bad.stderr


@requires_cad_env
def test_color_schema_and_runner_default_grey_inheritance(tmp_path: Path) -> None:
    """Manifest validates color enums; runner defaults omitted color and inherits grey."""
    dxf_path = tmp_path / "inherit.dxf"
    doc = archdraw.new_drawing()
    msp = doc.modelspace()
    archdraw.wall_rings(msp, [(0, 0), (5, 0), (5, 4), (0, 4)], 0.15, closed=True)
    msp.add_line((0, 2), (5, 2), dxfattribs={"layer": "A-EJES"})
    doc.saveas(dxf_path)

    cap = registry.load_registry(ROOT).capability("cad.sheets")
    base_inputs: dict[str, Any] = {
        "dxf": str(dxf_path),
        "name": "inherit",
        "project": "Demo",
        "color": "grey",
        "sheets": [
            {"layers": ["A-MUROS", "A-EJES"], "scale": 50, "paper": "A3", "title": "Grey"},
            {
                "layers": ["A-MUROS", "A-EJES"],
                "scale": 50,
                "paper": "A3",
                "title": "Colour",
                "color": "colour",
            },
        ],
    }
    validated = schema.validate(cap, base_inputs, tmp_path)
    assert validated["color"] == "grey"
    assert "color" not in validated["sheets"][0]
    assert validated["sheets"][1]["color"] == "colour"

    with pytest.raises(FacetError) as exc_piece:
        schema.validate(cap, {**base_inputs, "color": "sepia"}, tmp_path)
    assert "color" in (exc_piece.value.hint or "")
    bad_sheet = {**base_inputs["sheets"][0], "color": "sepia"}
    with pytest.raises(FacetError) as exc_sheet:
        schema.validate(cap, {**base_inputs, "sheets": [bad_sheet]}, tmp_path)
    assert "color" in (exc_sheet.value.hint or "")

    _proc, run_res = _invoke_runner(tmp_path, "run", inputs=base_inputs)
    assert run_res is not None
    assert [entry["color"] for entry in run_res["assets"][0]["properties"]["sheets"]] == [
        "grey",
        "colour",
    ]
    out_dir = tmp_path / "out"
    counts = _run_cad_python(
        tmp_path,
        f"""
import json
import matplotlib.image as mpimg

counts = []
for name in ["inherit-1.png", "inherit-2.png"]:
    pixels = mpimg.imread({str(out_dir)!r} + "/" + name)[..., :3]
    spread = pixels.max(axis=2) - pixels.min(axis=2)
    counts.append(int((spread > 0.05).sum()))
print(json.dumps(counts))
""",
    )
    assert counts[0] == 0
    assert counts[1] > MIN_COLOUR_PIXELS


@requires_cad_env
def test_runner_refuses_unknown_units_and_overflow_in_subprocess(tmp_path: Path) -> None:
    """Runner subprocess refuses both unknown $INSUNITS and un-fitted overflowing sheets."""
    unitless = tmp_path / "unitless.dxf"
    doc = archdraw.new_drawing()
    archdraw.wall_rings(doc.modelspace(), [(0, 0), (5, 0), (5, 4), (0, 4)], 0.15, closed=True)
    doc.header["$INSUNITS"] = 0
    doc.saveas(unitless)

    proc_u, _ = _invoke_runner(
        tmp_path,
        "run",
        inputs={
            "dxf": str(unitless),
            "name": "bad-units",
            "project": "Demo",
            "sheets": [{"state": "architectural", "scale": 50, "title": "Plan"}],
        },
        expect_ok=False,
    )
    assert proc_u.returncode != 0
    assert "$INSUNITS" in proc_u.stderr

    overflow_dxf = tmp_path / "overflow.dxf"
    handle = _sample_room_dxf(overflow_dxf)
    proc_o, _ = _invoke_runner(
        tmp_path,
        "run",
        inputs={
            "dxf": str(overflow_dxf),
            "name": "overflow",
            "project": "Demo",
            "sheets": [{"state": "architectural", "scale": 50, "paper": "A4", "title": "Plan"}],
        },
        expect_ok=False,
    )
    assert proc_o.returncode != 0
    assert "A-EJES" in proc_o.stderr
    assert handle in proc_o.stderr
    assert "1:500" in proc_o.stderr


@requires_cad_env
def test_verify_pdf_fails_when_page_count_or_size_differs(tmp_path: Path) -> None:
    """verify_pdf fails when PDF page count differs from sheets or page size differs > 0.5 mm."""
    dxf_path = tmp_path / "small.dxf"
    doc = archdraw.new_drawing()
    archdraw.wall_rings(doc.modelspace(), [(0, 0), (5, 0), (5, 4), (0, 4)], 0.15, closed=True)
    doc.saveas(dxf_path)

    inputs = {
        "dxf": str(dxf_path),
        "name": "small",
        "project": "Demo",
        "sheets": [
            {"state": "architectural", "scale": 50, "paper": "A4", "title": "Sheet 1"},
        ],
    }
    _proc, _res = _invoke_runner(tmp_path, "run", inputs=inputs)
    pdf_path = tmp_path / "out" / "small.pdf"
    wrong_size_inputs = {
        **inputs,
        "sheets": [{"state": "architectural", "scale": 50, "paper": "A2", "title": "Sheet 1"}],
    }
    _v1, res_size = _invoke_runner(
        tmp_path,
        "verify",
        inputs=wrong_size_inputs,
        assets=[pdf_path, tmp_path / "out" / "small-1.png"],
    )
    assert res_size is not None
    assert res_size["assets"][0]["passed"] is False
    assert res_size["assets"][1]["passed"] is False

    wrong_count_inputs = {
        **inputs,
        "sheets": [
            {"state": "architectural", "scale": 50, "paper": "A4", "title": "Sheet 1"},
            {"state": "site", "scale": 50, "paper": "A4", "title": "Sheet 2"},
        ],
    }
    _v2, res_count = _invoke_runner(
        tmp_path, "verify", inputs=wrong_count_inputs, assets=[pdf_path]
    )
    assert res_count is not None
    assert res_count["assets"][0]["passed"] is False


def test_window_framing_overrides_entity_extents(tmp_path: Path) -> None:
    """window=[x0, y0, x1, y1] sets the sheet frame instead of entity extents."""
    dxf_path = tmp_path / "wide.dxf"
    _sample_room_dxf(dxf_path)
    doc = ezdxf.readfile(dxf_path)
    mm_per_unit = sheets.drawing_mm_per_unit(doc)
    reg = registry.load_registry(ROOT)
    cap = reg.capability("cad.sheets")
    validated = schema.validate(
        cap,
        {
            "dxf": str(dxf_path),
            "name": "win-plan",
            "project": "Demo",
            "sheets": [
                {
                    "state": "architectural",
                    "scale": 50,
                    "paper": "A4",
                    "title": "Detail",
                    "window": [0.0, 0.0, 6.0, 4.0],
                }
            ],
        },
        tmp_path,
    )
    spec = sheets._build_sheet_spec(
        1, validated["sheets"][0], doc, mm_per_unit, archdraw.PLAN_STATES
    )
    assert spec.frame == (0.0, 0.0, 6.0, 4.0)
    assert spec.used_scale == ASKED_SCALE
    with pytest.raises(ValueError, match="x1 > x0"):
        sheets._build_sheet_spec(
            1,
            {**validated["sheets"][0], "window": [5.0, 0.0, 5.0, 4.0]},
            doc,
            mm_per_unit,
            archdraw.PLAN_STATES,
        )


@requires_cad_env
def test_bundled_sheets_demo_runs_and_verifies(tmp_path: Path) -> None:
    """Bundled examples/sheets-demo.toml renders two sheets from plan-layers.dxf and verifies."""
    piece = tomllib.loads((EXAMPLES / "sheets-demo.toml").read_text(encoding="utf-8"))
    inputs = {**piece["inputs"], "dxf": str(EXAMPLES / piece["inputs"]["dxf"])}
    _proc, run_res = _invoke_runner(tmp_path, "run", inputs=inputs)
    assert run_res is not None
    assert [asset["file"] for asset in run_res["assets"]] == [
        "sheets-demo.pdf",
        "sheets-demo-1.png",
        "sheets-demo-2.png",
    ]
    assert [entry["color"] for entry in run_res["assets"][0]["properties"]["sheets"]] == [
        "mono",
        "mono",
    ]
    out_dir = tmp_path / "out"
    assets = [out_dir / item["file"] for item in run_res["assets"]]
    _vproc, ver_res = _invoke_runner(tmp_path, "verify", inputs=inputs, assets=assets)
    assert ver_res is not None
    assert all(item["passed"] for item in ver_res["assets"])


def test_fit_selects_750(tmp_path: Path) -> None:
    """750 sits between 500 and 1000 in FIT_SERIES and fit=True picks 1:750 when 1:500 overflows."""
    assert SCALE_750 in sheets.FIT_SERIES
    idx_500 = sheets.FIT_SERIES.index(FIT_SCALE)
    idx_750 = sheets.FIT_SERIES.index(SCALE_750)
    idx_1000 = sheets.FIT_SERIES.index(SCALE_1000)
    assert idx_500 < idx_750 < idx_1000

    dxf_path = tmp_path / "site.dxf"
    doc = archdraw.new_drawing()
    doc.modelspace().add_lwpolyline(
        [(0.0, 0.0), (350.0, 0.0), (350.0, 200.0), (0.0, 200.0)],
        close=True,
        dxfattribs={"layer": "A-MUROS"},
    )
    doc.saveas(dxf_path)

    loaded = ezdxf.readfile(dxf_path)
    mm_per_unit = sheets.drawing_mm_per_unit(loaded)
    base_sheet = {
        "layers": ["A-MUROS"],
        "scale": FIT_SCALE,
        "paper": "A2",
        "orientation": "landscape",
        "title": "Site 750",
    }
    with pytest.raises(ValueError, match="1:750"):
        sheets._build_sheet_spec(1, base_sheet, loaded, mm_per_unit, archdraw.PLAN_STATES)

    spec = sheets._build_sheet_spec(
        1, {**base_sheet, "fit": True}, loaded, mm_per_unit, archdraw.PLAN_STATES
    )
    assert spec.asked_scale == FIT_SCALE
    assert spec.used_scale == SCALE_750


@requires_cad_env
def test_title_numbering_date(tmp_path: Path) -> None:
    """Title block displays 1/2, 2/2 and date; omitted date defaults to today UTC ISO date."""
    dxf_path = tmp_path / "plan.dxf"
    _sample_room_dxf(dxf_path)
    today_iso = datetime.now(UTC).date().isoformat()
    custom_date = "2026-05-01"

    base_inputs = {
        "dxf": str(dxf_path),
        "name": "dated-set",
        "project": "Proyecto Fecha",
        "sheets": [
            {"layers": ["A-MUROS"], "scale": 50, "paper": "A3", "title": "Hoja uno"},
            {"layers": ["A-MUROS"], "scale": 50, "paper": "A3", "title": "Hoja dos"},
        ],
    }
    _p1, res_default = _invoke_runner(tmp_path, "run", inputs=base_inputs)
    assert res_default is not None
    default_sheets = res_default["assets"][0]["properties"]["sheets"]
    assert [entry["date"] for entry in default_sheets] == [today_iso, today_iso]

    _p2, res_custom = _invoke_runner(
        tmp_path, "run", inputs={**base_inputs, "date": f"  {custom_date}  "}
    )
    assert res_custom is not None
    custom_sheets = res_custom["assets"][0]["properties"]["sheets"]
    assert [entry["date"] for entry in custom_sheets] == [custom_date, custom_date]

    probe = _run_cad_python(
        tmp_path,
        f"""
import json
import ezdxf
import archdraw
import sheets

doc = ezdxf.readfile({str(dxf_path)!r})
mm = sheets.drawing_mm_per_unit(doc)
defaults = sheets._SheetDefaults(color="mono", total_sheets=2, date={custom_date!r})
texts = []
for idx in (1, 2):
    spec = sheets._build_sheet_spec(
        idx,
        {{"layers": ["A-MUROS"], "scale": 50, "paper": "A3", "title": f"Sheet {{idx}}"}},
        doc,
        mm,
        archdraw.PLAN_STATES,
        defaults,
    )
    fig = sheets.render_sheet_figure(ezdxf.readfile({str(dxf_path)!r}), spec, "Demo", mm)
    texts.append([t.get_text() for t in fig.axes[1].texts])
print(json.dumps(texts))
""",
    )
    assert "1/2" in probe[0]
    assert custom_date in probe[0]
    assert "2/2" in probe[1]
    assert custom_date in probe[1]


def _probe_overlay_cases(tmp_path: Path, dxf_path: Path) -> dict[str, Any]:
    """Render overlay test cases in the cad venv and return overlay texts/patches/bar width."""
    return _run_cad_python(
        tmp_path,
        f"""
import json
import ezdxf
import matplotlib.patches as mpatches
import archdraw
import sheets

def inspect(north, scale_bar, scale):
    doc = ezdxf.readfile({str(dxf_path)!r})
    mm = sheets.drawing_mm_per_unit(doc)
    raw = {{
        "layers": ["A-MUROS"],
        "scale": scale,
        "paper": "A2",
        "title": "Plan",
        "north": north,
        "scale-bar": scale_bar,
    }}
    spec = sheets._build_sheet_spec(1, raw, doc, mm, archdraw.PLAN_STATES)
    fig = sheets.render_sheet_figure(ezdxf.readfile({str(dxf_path)!r}), spec, "Demo", mm)
    overlay_ax = fig.axes[1]
    rect_widths = [
        float(p.get_width())
        for p in overlay_ax.patches
        if isinstance(p, mpatches.Rectangle) and abs(float(p.get_height()) - 2.4) < 1e-6
    ]
    return {{
        "texts": [t.get_text() for t in overlay_ax.texts],
        "patches": len(overlay_ax.patches),
        "bar_mm": sum(rect_widths),
        "used_scale": spec.used_scale,
    }}

print(json.dumps({{
    "off": inspect(False, False, 50),
    "on_50": inspect(True, True, 50),
    "on_750": inspect(True, True, 750),
}}))
""",
    )


@requires_cad_env
def test_north_scale_bar(tmp_path: Path) -> None:
    """north=true adds 'N'+patches and scale-bar=true adds '0', 'm' calibrated to used_scale."""
    for scale in sheets.FIT_SERIES:
        length_m = sheets_overlay.scale_bar_length_m(scale)
        paper_mm = length_m * M_TO_MM / scale
        assert BAR_MIN_MM - 1e-6 <= paper_mm <= BAR_MAX_MM + 1e-6

    dxf_path = tmp_path / "overlay.dxf"
    _sample_room_dxf(dxf_path)

    cap = registry.load_registry(ROOT).capability("cad.sheets")
    validated = schema.validate(
        cap,
        {
            "dxf": str(dxf_path),
            "name": "overlay-set",
            "project": "Demo",
            "date": "2026-06-15",
            "sheets": [
                {
                    "layers": ["A-MUROS"],
                    "scale": 50,
                    "paper": "A3",
                    "title": "Overlay",
                    "north": True,
                    "scale-bar": True,
                }
            ],
        },
        tmp_path,
    )
    assert validated["sheets"][0]["north"] is True
    assert validated["sheets"][0]["scale-bar"] is True

    probe = _probe_overlay_cases(tmp_path, dxf_path)
    off = probe["off"]
    assert off["patches"] == BASE_OVERLAY_PATCHES
    assert "N" not in off["texts"]
    assert "0" not in off["texts"]

    for case, expected_m in ((probe["on_50"], "2 m"), (probe["on_750"], "20 m")):
        assert case["patches"] == NORTH_BAR_OVERLAY_PATCHES
        assert "N" in case["texts"]
        assert "0" in case["texts"]
        assert expected_m in case["texts"]
        assert BAR_MIN_MM <= case["bar_mm"] <= BAR_MAX_MM

    _p, run_res = _invoke_runner(
        tmp_path,
        "run",
        inputs={
            "dxf": str(dxf_path),
            "name": "overlay-run",
            "project": "Demo",
            "sheets": [
                {
                    "layers": ["A-MUROS"],
                    "scale": 50,
                    "paper": "A3",
                    "title": "With Overlays",
                    "north": True,
                    "scale-bar": True,
                }
            ],
        },
    )
    assert run_res is not None
    sheet_props = run_res["assets"][0]["properties"]["sheets"][0]
    assert sheet_props["north"] is True
    assert sheet_props["scale_bar"] is True
