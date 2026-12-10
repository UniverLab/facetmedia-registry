"""The canvas manifest, its registry listing and the vendored bundle pins.

The registry suite runs without the core, so the manifest is asserted as
data: ``facet run`` validates pieces against these fields before the
runner sees them. The bundle pins are asserted from ``vendor/BUILD.json``
and the bundle itself: exact editor versions, only the en/es locales, no
diagram-conversion chunks, no external hosts, at most 6 MB.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from facet_registry import facet_capability
from facetmedia.schema import validate

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "canvas"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
VENDOR = PACKAGE / "vendor"
BUILD = json.loads((VENDOR / "BUILD.json").read_text(encoding="utf-8"))
REVIEW = MANIFEST["capabilities"]["review"]
MARKS = MANIFEST["capabilities"]["marks"]
NAME_PATTERN = "^[a-z0-9][a-z0-9-]*$"
SIZE_LIMIT_MB = 6
#: An origin is an [x, y] pair, like every converted point.
PAIR_AXES = 2
#: Two canvas pixels per unit in the validation piece.
SCALE = 2
#: Default snap distance in unit for reference grid axes.
DEFAULT_GRID_SNAP = 0.5
#: Custom snap distance used when validating a grid-enabled piece.
CUSTOM_GRID_SNAP = 0.25


def _vendor_bytes() -> int:
    return sum(path.stat().st_size for path in VENDOR.rglob("*") if path.is_file())


def test_the_registry_lists_canvas() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "canvas" in names


def test_the_package_is_a_light_stdlib_python_env() -> None:
    assert MANIFEST["name"] == "canvas"
    assert MANIFEST["version"] == "0.3.1"
    assert MANIFEST["requires_facet"] == ">=0.1.0b2,<0.2"
    assert MANIFEST["facet"] == "image"
    assert MANIFEST["engine"]["type"] == "python-env"
    assert MANIFEST["engine"]["python"] == "3.12"
    assert MANIFEST["transport"]["type"] == "cli"
    assert MANIFEST["transport"]["entry"] == "runner.py"
    requirements = MANIFEST["requirements"]
    assert requirements["gpu"] is False
    assert requirements["exclusive"] is False
    assert requirements["platforms"] == ["linux"]
    assert "models" not in MANIFEST
    subjects = [entry["subject"] for entry in MANIFEST["licenses"]]
    assert subjects == ["Excalidraw", "react", "react-dom"]


def test_the_pyproject_has_no_runtime_dependencies() -> None:
    pyproject = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["dependencies"] == []
    assert pyproject["tool"]["uv"]["package"] is False
    assert (PACKAGE / "uv.lock").is_file()


def test_review_opens_any_image_for_a_person() -> None:
    assert set(MANIFEST["capabilities"]) == {"review", "marks"}
    assert REVIEW["kind"] == "text"
    assert REVIEW["preview"] == {"viewer": "generic"}
    assert REVIEW["preview_tool"] == {"label": "Mark up", "accepts": ["image"]}
    assert REVIEW["i18n"]["es"]["summary"]
    inputs = REVIEW["inputs"]
    assert set(inputs) == {
        "image",
        "scene",
        "name",
        "unit",
        "scale",
        "origin",
        "theme",
        "y-up",
        "grid-x",
        "grid-y",
        "grid-snap",
    }
    assert inputs["grid-x"]["type"] == "array" and inputs["grid-x"]["default"] == []
    assert inputs["grid-x"]["items"]["label"]["type"] == "string"
    assert inputs["grid-x"]["items"]["label"]["required"] is True
    assert inputs["grid-x"]["items"]["at"]["type"] == "number"
    assert inputs["grid-x"]["items"]["at"]["required"] is True
    assert inputs["grid-y"]["type"] == "array" and inputs["grid-y"]["default"] == []
    assert inputs["grid-y"]["items"]["label"]["type"] == "string"
    assert inputs["grid-y"]["items"]["label"]["required"] is True
    assert inputs["grid-y"]["items"]["at"]["type"] == "number"
    assert inputs["grid-y"]["items"]["at"]["required"] is True
    assert inputs["grid-snap"]["type"] == "number"
    assert inputs["grid-snap"]["default"] == DEFAULT_GRID_SNAP
    assert inputs["grid-snap"]["min"] == 0
    assert inputs["y-up"]["type"] == "boolean" and inputs["y-up"]["default"] is False
    assert inputs["image"]["type"] == "path" and inputs["image"]["required"] is False
    assert inputs["scene"]["type"] == "path" and inputs["scene"]["required"] is False
    assert "at least one of image or scene" in inputs["scene"]["description"]
    assert inputs["name"]["pattern"] == NAME_PATTERN and inputs["name"]["required"] is True
    assert inputs["unit"] == {
        "type": "string",
        "default": "px",
        "description": inputs["unit"]["description"],
    }
    assert inputs["scale"]["type"] == "number" and inputs["scale"]["default"] == 1
    assert inputs["origin"]["type"] == "array" and inputs["origin"]["default"] == [0, 0]
    assert inputs["origin"]["min_items"] == PAIR_AXES
    assert inputs["origin"]["max_items"] == PAIR_AXES
    assert inputs["origin"]["items"] == {"type": "number"}
    assert inputs["theme"]["type"] == "enum"
    assert inputs["theme"]["values"] == ["dark", "light"]
    assert inputs["theme"]["default"] == "dark"


def test_marks_reads_a_round_back_as_data() -> None:
    assert MARKS["kind"] == "text"
    assert MARKS["preview"] == {"viewer": "generic"}
    assert "preview_tool" not in MARKS
    assert MARKS["i18n"]["es"]["summary"]
    inputs = MARKS["inputs"]
    assert set(inputs) == {"review", "round", "name", "y-up"}
    assert inputs["y-up"]["type"] == "boolean" and "default" not in inputs["y-up"]
    assert inputs["review"]["type"] == "path" and inputs["review"]["required"] is True
    assert inputs["round"]["type"] == "integer" and inputs["round"]["min"] == 1
    assert "default" not in inputs["round"]
    assert inputs["name"]["pattern"] == NAME_PATTERN and inputs["name"]["required"] is True


def test_the_runner_registers_doctor_and_serve() -> None:
    text = (PACKAGE / "runner.py").read_text(encoding="utf-8")
    assert '@runner.verb("doctor")' in text
    assert '@runner.verb("serve")' in text


def test_a_review_piece_with_a_numeric_origin_validates(tmp_path: Path) -> None:
    """facet accepts the [x, y] origin pair and keeps it for the runner."""
    (tmp_path / "photo.png").write_bytes(b"png")
    piece = {
        "image": "photo.png",
        "name": "board",
        "unit": "mm",
        "scale": SCALE,
        "origin": [10, 20],
    }
    values = validate(facet_capability("canvas.review"), piece, tmp_path)
    assert values["origin"] == [10, 20]
    assert values["unit"] == "mm"
    assert values["scale"] == SCALE
    assert values["image"].endswith("photo.png")


def test_a_scene_only_review_piece_validates(tmp_path: Path) -> None:
    """Facet accepts a scene without an image; the runner refuses neither."""
    (tmp_path / "scene.excalidraw").write_text('{"elements": []}', encoding="utf-8")
    piece = {"scene": "scene.excalidraw", "name": "board"}
    values = validate(facet_capability("canvas.review"), piece, tmp_path)
    assert values["scene"].endswith("scene.excalidraw")
    assert values.get("image") is None


def test_a_review_piece_with_reference_grid_validates(tmp_path: Path) -> None:
    """Facet accepts top-level grid-x, grid-y, and grid-snap inputs."""
    (tmp_path / "plan.svg").write_text("<svg/>", encoding="utf-8")
    piece = {
        "image": "plan.svg",
        "name": "plan",
        "unit": "m",
        "scale": 50,
        "y-up": True,
        "grid-x": [{"label": "1", "at": 0.0}, {"label": "2", "at": 6.0}],
        "grid-y": [{"label": "A", "at": 0.0}, {"label": "B", "at": 4.0}],
        "grid-snap": CUSTOM_GRID_SNAP,
    }
    values = validate(facet_capability("canvas.review"), piece, tmp_path)
    assert values["grid-x"] == [{"label": "1", "at": 0.0}, {"label": "2", "at": 6.0}]
    assert values["grid-y"] == [{"label": "A", "at": 0.0}, {"label": "B", "at": 4.0}]
    assert values["grid-snap"] == CUSTOM_GRID_SNAP


def test_the_build_pins_every_version() -> None:
    assert BUILD == {
        "node": "22.21.0",
        "esbuild": "0.28.2",
        "react": "18.3.1",
        "react-dom": "18.3.1",
        "@excalidraw/excalidraw": "0.18.1",
    }


def test_the_bundle_is_small_and_self_hosted() -> None:
    assert (VENDOR / "editor.js").is_file()
    assert (VENDOR / "editor.css").is_file()
    assert (VENDOR / "assets" / "fonts" / "Virgil" / "Virgil-Regular.woff2").is_file()
    assert not (VENDOR / "assets" / "fonts" / "Xiaolai").exists()
    assert _vendor_bytes() <= SIZE_LIMIT_MB * 1024 * 1024
    scripts = sorted(path for path in VENDOR.glob("*.js"))
    assert scripts, "the build emitted no editor chunks"
    for path in scripts:
        text = path.read_text(encoding="utf-8", errors="replace")
        assert "esm.sh" not in text, f"{path.name} still names the CDN fallback"
        assert "graphToExcalidraw" not in text, f"{path.name} bundles diagram conversion"
    editor = (VENDOR / "editor.js").read_text(encoding="utf-8")
    assert 'import("@excalidraw/mermaid-to-excalidraw")' in editor


def test_only_the_en_and_es_locales_ship() -> None:
    names = sorted(path.name for path in VENDOR.glob("*.js"))
    assert any(name.startswith("en-") for name in names), names
    assert any(name.startswith("es-") for name in names), names
    shipped = [name for name in names if name.startswith(tuple(_OTHER_LOCALES))]
    assert shipped == [], shipped


#: Every locale prefix Excalidraw 0.18.1 ships except en and es.
_OTHER_LOCALES = frozenset(
    {
        "ar-",
        "az-",
        "bg-",
        "bn-",
        "ca-",
        "cs-",
        "da-",
        "de-",
        "el-",
        "eu-",
        "fa-",
        "fi-",
        "fr-",
        "gl-",
        "he-",
        "hi-",
        "hu-",
        "id-",
        "it-",
        "ja-",
        "kaa-",
        "kab-",
        "kk-",
        "km-",
        "ko-",
        "ku-",
        "lt-",
        "lv-",
        "mr-",
        "my-",
        "nb-",
        "nl-",
        "nn-",
        "oc-",
        "pa-",
        "pl-",
        "pt-BR-",
        "pt-PT-",
        "ro-",
        "ru-",
        "si-",
        "sk-",
        "sl-",
        "sv-",
        "ta-",
        "th-",
        "tr-",
        "uk-",
        "vi-",
        "zh-CN-",
        "zh-HK-",
        "zh-TW-",
    }
)
