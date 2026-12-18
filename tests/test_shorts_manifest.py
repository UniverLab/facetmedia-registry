"""The shorts manifest, its index entry and the render schema it declares.

The registry suite runs without the core, so the input contract is
asserted as data: ``facet run`` validates pieces against these fields
before the runner sees them, and the runner's own checks cover what the
schema cannot express (missing narration, media, over-long scripts).
The package is a CPU python-env with pinned imageio-ffmpeg, NumPy,
soundfile and Pillow, the capability is ``shorts.render`` of kind
video with the video viewer, and ``index.toml`` is the only way a
package reaches the registry.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "shorts"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
CAPABILITY = MANIFEST["capabilities"]["render"]
INPUTS = CAPABILITY["inputs"]
MAX_SCRIPT_CHARS = 2000
DEFAULT_DUCK_DB = -12.0
DUCK_MIN = -30
DUCK_MAX = 0
RAM_GB = 2
DISK_GB = 0.5


def test_the_package_is_a_cpu_python_env_for_video() -> None:
    assert MANIFEST["name"] == "shorts"
    assert MANIFEST["version"] == "0.1.0"
    assert MANIFEST["requires_facet"] == ">=0.1.0b2,<0.2"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["facet"] == "video"
    assert MANIFEST["provider"] == "UniverLab · NumPy + Pillow + FFmpeg"
    assert MANIFEST["tool_name"] == "Shorts"
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    requirements = MANIFEST["requirements"]
    assert requirements["gpu"] is False
    assert requirements["ram_gb"] == RAM_GB
    assert requirements["disk_gb"] == DISK_GB
    assert requirements["exclusive"] is False
    assert requirements["platforms"] == ["linux"]
    assert [license_["spdx"] for license_ in MANIFEST["licenses"]] == [
        "BSD-2-Clause",
        "GPL-3.0-or-later",
        "BSD-3-Clause",
        "BSD-3-Clause",
        "MIT-CMU",
    ]
    assert [license_["subject"] for license_ in MANIFEST["licenses"]] == [
        "imageio-ffmpeg",
        "FFmpeg",
        "numpy",
        "soundfile",
        "pillow",
    ]
    assert "models" not in MANIFEST


def test_the_pyproject_pins_the_four_render_dependencies() -> None:
    pyproject = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["dependencies"] == [
        "imageio-ffmpeg==0.6.0",
        "numpy==2.5.4",
        "pillow==13.0.0",
        "soundfile==0.13.1",
    ]
    assert pyproject["tool"]["uv"]["package"] is False
    assert (PACKAGE / "uv.lock").is_file()


def test_the_capability_is_render_video_with_the_video_viewer() -> None:
    assert CAPABILITY["kind"] == "video"
    assert CAPABILITY["preview"] == {"viewer": "video"}
    assert MANIFEST["capabilities"].keys() == {"render"}
    assert "summary" in CAPABILITY and CAPABILITY["summary"]
    assert "summary" in CAPABILITY["i18n"]["es"] and CAPABILITY["i18n"]["es"]["summary"]


def test_the_capability_declares_exactly_the_seven_inputs() -> None:
    assert set(INPUTS) == {
        "script",
        "segments",
        "narration",
        "media",
        "music",
        "duck-db",
        "name",
    }


def _field(name: str) -> dict[str, Any]:
    field = INPUTS[name]
    assert isinstance(field, dict), name
    return field


def test_script_declares_the_length_maximum() -> None:
    field = _field("script")
    assert field["type"] == "string"
    assert field.get("required", False) is False
    assert str(MAX_SCRIPT_CHARS) in field["description"]
    assert "E_SHORT_TOO_LONG" in field["description"]


def test_segments_carry_text_and_media_per_line() -> None:
    field = _field("segments")
    assert field["type"] == "array"
    assert str(MAX_SCRIPT_CHARS) in field["description"]
    items = field["items"]
    assert items["text"]["type"] == "string"
    assert items["text"]["required"] is True
    assert items["media"]["type"] == "path"
    assert items["media"]["required"] is True


def test_narration_is_a_required_path() -> None:
    assert _field("narration")["required"] is True
    assert _field("narration")["type"] == "path"


def test_media_is_an_optional_path_array_with_stock_allowed() -> None:
    field = _field("media")
    assert field["type"] == "array"
    assert field.get("required", False) is False
    assert field["items"]["type"] == "path"
    assert "stock" in field["description"]


def test_music_and_duck_db_carry_the_mix_defaults() -> None:
    assert _field("music")["type"] == "path"
    assert _field("music").get("required", False) is False
    duck = _field("duck-db")
    assert duck["type"] == "number"
    assert duck["default"] == DEFAULT_DUCK_DB
    assert (duck["min"], duck["max"]) == (DUCK_MIN, DUCK_MAX)


def test_name_is_a_required_pattern() -> None:
    assert _field("name")["required"] is True
    assert _field("name")["type"] == "string"
    assert _field("name")["pattern"] == "^[a-z0-9][a-z0-9-]*$"


def test_the_guard_matches_the_runner_constant() -> None:
    runner = (PACKAGE / "runner.py").read_text(encoding="utf-8")
    assert f"MAX_SCRIPT_CHARS = {MAX_SCRIPT_CHARS}" in runner
    assert "E_SHORT_TOO_LONG" in runner


def test_the_index_carries_the_package() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "shorts" in names
    assert (PACKAGE / "package.toml").is_file()


def test_the_root_readme_lists_shorts_under_video() -> None:
    lines = (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
    rows = [line for line in lines if line.startswith("| video | shorts |")]
    assert len(rows) == 1


def test_the_user_docs_name_the_guard_and_the_outputs() -> None:
    docs = (ROOT / "docs" / "shorts.md").read_text(encoding="utf-8")
    assert "shorts.render" in docs
    assert "E_SHORT_TOO_LONG" in docs
    assert "1080x1920" in docs
    assert ".facet.json" in docs


def test_the_bundled_example_is_tagged_and_self_contained() -> None:
    piece = PACKAGE / "examples" / "render.toml"
    data = tomllib.loads(piece.read_text(encoding="utf-8"))
    assert data["capability"] == "shorts.render"
    for segment in data["inputs"]["segments"]:
        assert (piece.parent / str(segment["media"])).is_file()
    assert (piece.parent / str(data["inputs"]["narration"])).is_file()
