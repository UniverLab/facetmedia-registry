"""The d2 manifest: image facet, pinned D2 0.12.0 binary, MPL-2.0, no browser.

Verifies the manifest structure, the licenses (D2 under MPL-2.0, pillow),
the pinned Linux amd64 tar.gz release and its model-watch row, the single
diagram capability with its Spanish summary, the package uv project, and the
registry index entry. Also asserts the paid layout engine name appears
nowhere in the package: the whole render must stay on the bundled ELK
engine.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

from facet_registry import facet_capability

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "d2"
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
PYPROJECT: dict[str, Any] = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
INDEX: dict[str, Any] = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
PINS: dict[str, Any] = tomllib.loads(
    (ROOT / "graphs" / "model-watch" / "watched-pins.toml").read_text(encoding="utf-8")
)
README = (ROOT / "README.md").read_text(encoding="utf-8")

MODEL_ID = "d2-0.12.0-linux-amd64"
MODEL_URL = "https://github.com/d2lang/d2/releases/download/v0.12.0/d2-v0.12.0-linux-amd64.tar.gz"
MODEL_SHA256 = "8daa31858e841345798c8b1ab54ef815f07b3f4318f39e764784d23178124001"
MODEL_BYTES = 20652347
MODEL_PATH = "d2/0.12.0/linux-amd64/d2-v0.12.0-linux-amd64.tar.gz"
SUMMARY_LIMIT = 200
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
BANNED_ENGINE = "tala"


def _package_text_files() -> list[Path]:
    """Every hand-written text file of the package (examples included)."""
    files = [PACKAGE / "package.toml", PACKAGE / "pyproject.toml"]
    files.extend(sorted((PACKAGE).glob("*.py")))
    files.extend(sorted((PACKAGE / "skill").glob("*.md")))
    files.extend(sorted((PACKAGE / "examples").glob("*.d2")))
    files.append(PACKAGE / "README.md")
    return files


def test_package_identity_and_no_browser() -> None:
    assert MANIFEST["name"] == "d2"
    assert MANIFEST["facet"] == "image"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert MANIFEST["requirements"]["gpu"] is False
    assert MANIFEST["requirements"]["platforms"] == ["linux"]
    assert "browser" not in MANIFEST
    raw_toml = (PACKAGE / "package.toml").read_text(encoding="utf-8").lower()
    assert "playwright" not in raw_toml
    assert "chromium" not in raw_toml


def test_licenses_record_d2_mpl_and_pillow() -> None:
    licenses = {item["subject"]: item["spdx"] for item in MANIFEST["licenses"]}
    assert licenses == {
        "D2": "MPL-2.0",
        "pillow": "MIT-CMU",
    }


def test_model_pin_and_watched_pins_match() -> None:
    models = {item["id"]: item for item in MANIFEST["models"]}
    assert set(models) == {MODEL_ID}
    model = models[MODEL_ID]
    assert model["spdx"] == "MPL-2.0"
    assert model["commercial_use"] is True
    assert model["requires_acceptance"] is False
    assert model["terms_url"] == "https://github.com/d2lang/d2/blob/master/LICENSE.txt"
    assert model["url"] == MODEL_URL
    assert model["sha256"] == MODEL_SHA256
    assert re.fullmatch(r"[0-9a-f]{64}", model["sha256"])
    assert model["bytes"] == MODEL_BYTES
    assert model["path"] == MODEL_PATH

    pins = [pin for pin in PINS["pin"] if pin["package"] == "d2"]
    assert len(pins) == 1
    pin = pins[0]
    assert pin["id"] == MODEL_ID
    assert pin["kind"] == "github-release"
    assert pin["repo"] == "d2lang/d2"
    assert pin["tag"] == "v0.12.0"
    assert pin["url"] == MODEL_URL
    assert pin["sha256"] == MODEL_SHA256
    assert pin["check"] == "https://api.github.com/repos/d2lang/d2/releases/latest"


def test_diagram_capability_shape() -> None:
    cap = MANIFEST["capabilities"]["diagram"]
    loaded = facet_capability("d2.diagram")
    assert loaded.kind == "image"
    assert loaded.viewer == "image"
    assert cap["kind"] == "image"
    assert cap["preview"] == {"viewer": "image"}
    assert len(cap["i18n"]["es"]["summary"]) <= SUMMARY_LIMIT
    inputs = cap["inputs"]
    assert set(inputs) == {"source", "name", "format"}
    assert inputs["source"]["type"] == "path"
    assert inputs["source"]["required"] is True
    assert inputs["name"]["type"] == "string"
    assert inputs["name"]["required"] is True
    assert NAME_RE.pattern == inputs["name"]["pattern"]
    assert inputs["format"]["type"] == "enum"
    assert inputs["format"]["values"] == ["svg", "png"]
    assert inputs["format"]["default"] == "svg"


def test_pyproject_and_uv_lock_present() -> None:
    assert PYPROJECT["project"]["name"] == "facet-d2"
    assert PYPROJECT["project"]["version"] == "0.1.0"
    assert PYPROJECT["project"]["dependencies"] == ["pillow==13.0.0"]
    assert PYPROJECT["tool"]["uv"]["package"] is False
    assert (PACKAGE / "uv.lock").is_file()


def test_index_lists_d2_after_mermaid() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "d2" in names
    assert names.index("d2") == names.index("mermaid") + 1
    assert "| image | d2 |" in README


def test_no_banned_engine_string_anywhere() -> None:
    for path in _package_text_files():
        assert path.is_file(), path
        text = path.read_text(encoding="utf-8")
        assert BANNED_ENGINE not in text.lower(), f"{path} names the paid engine"
