"""The typst manifest: text facet, pinned Typst 0.15.1 binary, and no Chromium.

Verifies the manifest structure, licenses (Typst, Lilaq, Touying, pypdfium2,
pillow), the pinned Linux musl tar.xz release and its model-watch row, the
three capabilities (document, plot, slides) with Spanish summaries, the package
uv project, and the registry/docs entries.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

from facet_registry import facet_capability

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "typst"
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
PYPROJECT: dict[str, Any] = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
INDEX: dict[str, Any] = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
PINS: dict[str, Any] = tomllib.loads(
    (ROOT / "graphs" / "model-watch" / "watched-pins.toml").read_text(encoding="utf-8")
)

MODEL_ID = "typst-0.15.1-linux-x86_64"
MODEL_URL = (
    "https://github.com/typst/typst/releases/download/v0.15.1/"
    "typst-x86_64-unknown-linux-musl.tar.xz"
)
MODEL_SHA256 = "a6d077d0a95eed5a2eba715b2dae06be954f624ccbf85758a03f389ded33118c"
MODEL_BYTES = 17_462_992
MODEL_PATH = "typst/0.15.1/linux-x86_64/typst-x86_64-unknown-linux-musl.tar.xz"
SUMMARY_LIMIT = 200
DEFAULT_PPI = 144
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def test_package_identity_and_no_chromium() -> None:
    assert MANIFEST["name"] == "typst"
    assert MANIFEST["facet"] == "text"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert MANIFEST["requirements"]["gpu"] is False
    assert MANIFEST["requirements"]["platforms"] == ["linux"]
    assert "browser" not in MANIFEST
    raw_toml = (PACKAGE / "package.toml").read_text(encoding="utf-8").lower()
    assert "playwright" not in raw_toml


def test_licenses_cover_typst_lilaq_touying_pypdfium2_and_pillow() -> None:
    licenses = {item["subject"]: item["spdx"] for item in MANIFEST["licenses"]}
    assert licenses == {
        "Typst": "Apache-2.0",
        "Lilaq": "MIT",
        "Touying": "MIT",
        "pypdfium2": "Apache-2.0",
        "pillow": "MIT-CMU",
    }


def test_model_pin_and_watched_pins_match() -> None:
    models = {item["id"]: item for item in MANIFEST["models"]}
    assert set(models) == {MODEL_ID}
    model = models[MODEL_ID]
    assert model["spdx"] == "Apache-2.0"
    assert model["commercial_use"] is True
    assert model["requires_acceptance"] is False
    assert model["terms_url"] == "https://www.apache.org/licenses/LICENSE-2.0"
    assert model["url"] == MODEL_URL
    assert model["sha256"] == MODEL_SHA256
    assert model["bytes"] == MODEL_BYTES
    assert model["path"] == MODEL_PATH

    pins = [pin for pin in PINS["pin"] if pin["package"] == "typst"]
    assert len(pins) == 1
    pin = pins[0]
    assert pin["id"] == MODEL_ID
    assert pin["kind"] == "github-release"
    assert pin["repo"] == "typst/typst"
    assert pin["tag"] == "v0.15.1"
    assert pin["url"] == MODEL_URL
    assert pin["sha256"] == MODEL_SHA256
    assert pin["check"] == "https://api.github.com/repos/typst/typst/releases/latest"


def test_document_capability_shape() -> None:
    cap = MANIFEST["capabilities"]["document"]
    loaded = facet_capability("typst.document")
    assert loaded.kind == "document"
    assert loaded.viewer == "document"
    assert cap["kind"] == "document"
    assert cap["preview"] == {"viewer": "document"}
    assert len(cap["i18n"]["es"]["summary"]) <= SUMMARY_LIMIT
    inputs = cap["inputs"]
    assert set(inputs) == {"main", "name", "ppi"}
    assert inputs["main"]["type"] == "path"
    assert inputs["main"]["required"] is True
    assert inputs["name"]["type"] == "string"
    assert inputs["name"]["required"] is True
    assert NAME_RE.pattern == inputs["name"]["pattern"]
    assert inputs["ppi"]["type"] == "integer"
    assert inputs["ppi"]["default"] == DEFAULT_PPI


def test_plot_capability_shape() -> None:
    cap = MANIFEST["capabilities"]["plot"]
    loaded = facet_capability("typst.plot")
    assert loaded.kind == "image"
    assert loaded.viewer == "image"
    assert cap["kind"] == "image"
    assert cap["preview"] == {"viewer": "image"}
    assert len(cap["i18n"]["es"]["summary"]) <= SUMMARY_LIMIT
    inputs = cap["inputs"]
    assert set(inputs) == {"main", "name", "format", "ppi"}
    assert inputs["format"]["type"] == "enum"
    assert inputs["format"]["values"] == ["png", "svg"]
    assert inputs["format"]["default"] == "png"
    assert inputs["ppi"]["default"] == DEFAULT_PPI


def test_slides_capability_shape() -> None:
    cap = MANIFEST["capabilities"]["slides"]
    loaded = facet_capability("typst.slides")
    assert loaded.kind == "document"
    assert loaded.viewer == "slides"
    assert cap["kind"] == "document"
    assert cap["preview"] == {"viewer": "slides"}
    assert len(cap["i18n"]["es"]["summary"]) <= SUMMARY_LIMIT
    inputs = cap["inputs"]
    assert set(inputs) == {"main", "name", "ppi", "notes"}
    assert inputs["ppi"]["default"] == DEFAULT_PPI
    notes = inputs["notes"]
    assert notes["type"] == "array"
    assert notes["required"] is False
    assert notes["items"]["page"]["type"] == "integer"
    assert notes["items"]["page"]["min"] == 1
    assert notes["items"]["text"]["type"] == "string"


def test_pyproject_and_uv_lock_present() -> None:
    assert PYPROJECT["project"]["name"] == "facet-typst"
    assert PYPROJECT["project"]["version"] == "0.1.0"
    assert PYPROJECT["project"]["dependencies"] == ["pypdfium2==5.15.2", "pillow==13.0.0"]
    assert PYPROJECT["tool"]["uv"]["package"] is False
    assert (PACKAGE / "uv.lock").is_file()


def test_index_docs_and_root_readme_list_typst() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "typst" in names
    assert names.index("typst") == names.index("letria") + 1
    root_readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "| text | typst |" in root_readme
    doc_text = (ROOT / "docs" / "typst.md").read_text(encoding="utf-8")
    for cap in ("typst.document", "typst.plot", "typst.slides"):
        assert cap in doc_text
