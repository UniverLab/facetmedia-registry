"""The docling manifest, skill, lock and docs: the static contract.

The package extracts structured PDFs (headings and tables) to Markdown
and Docling JSON, CPU-first with optional CUDA GPU acceleration, so these
tests pin the manifest fields, the MIT/runtime licence table, the extract
inputs, the skill shape, the lockfile and the docs.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

from facet_registry import facet_capability

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "docling"
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
PYPROJECT: dict[str, Any] = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
LOCK = (PACKAGE / "uv.lock").read_text(encoding="utf-8")
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
EXAMPLE = tomllib.loads((PACKAGE / "examples" / "extract.toml").read_text(encoding="utf-8"))
PINNED = "docling==2.159.1"
SUMMARY_LIMIT = 200


def test_manifest_identity_and_text_facet() -> None:
    assert MANIFEST["name"] == "docling"
    assert MANIFEST["version"] == "0.1.0"
    assert MANIFEST["requires_facet"] == ">=0.1.0b2,<0.2"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["provider"] == "LF AI & Data (Docling)"
    assert MANIFEST["tool_name"] == "Docling"
    assert MANIFEST["facet"] == "text"
    assert "models" not in MANIFEST
    assert "uses" not in MANIFEST


def test_engine_and_requirements_default_to_cpu() -> None:
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    requirements = MANIFEST["requirements"]
    assert requirements == {
        "gpu": False,
        "ram_gb": 4,
        "disk_gb": 4,
        "exclusive": True,
        "platforms": ["linux"],
    }


def test_licenses_record_mit_and_runtime_stack() -> None:
    licenses = {entry["subject"]: entry["spdx"] for entry in MANIFEST["licenses"]}
    assert licenses["docling"] == "MIT"
    assert licenses["docling-core"] == "MIT"
    assert licenses["docling-parse"] == "MIT"
    assert licenses["docling-ibm-models"] == "MIT"
    assert licenses["pydantic"] == "MIT"
    assert licenses["pypdfium2"] == "Apache-2.0"
    assert licenses["rapidocr"] == "Apache-2.0"
    assert licenses["torch"] == "BSD-3-Clause"


def test_extract_capability_shape() -> None:
    capability = MANIFEST["capabilities"]["extract"]
    loaded = facet_capability("docling.extract")
    assert loaded.kind == "text"
    assert loaded.viewer == "generic"
    assert capability["kind"] == "text"
    assert capability["preview"] == {"viewer": "generic"}
    assert len(capability["summary"]) <= SUMMARY_LIMIT
    assert len(capability["i18n"]["es"]["summary"]) <= SUMMARY_LIMIT
    inputs = capability["inputs"]
    assert set(inputs) == {"source", "name", "format", "device", "ocr"}
    assert inputs["source"]["type"] == "path"
    assert inputs["source"]["required"] is True
    assert inputs["name"]["type"] == "string"
    assert inputs["name"]["required"] is True
    assert NAME_RE.pattern == inputs["name"]["pattern"]
    assert inputs["format"]["type"] == "enum"
    assert inputs["format"]["values"] == ["markdown", "json", "both"]
    assert inputs["format"]["default"] == "both"
    assert inputs["device"]["type"] == "enum"
    assert inputs["device"]["values"] == ["cpu", "cuda", "auto"]
    assert inputs["device"]["default"] == "cpu"
    assert inputs["ocr"]["type"] == "boolean"
    assert inputs["ocr"]["default"] is False


def test_pyproject_and_lock_pin_docling() -> None:
    assert PYPROJECT["project"]["name"] == "facet-docling"
    assert PYPROJECT["project"]["license"] == "MIT"
    assert PYPROJECT["project"]["requires-python"] == ">=3.12,<3.13"
    assert PYPROJECT["tool"]["uv"] == {"package": False}
    assert PYPROJECT["project"]["dependencies"] == [PINNED]
    assert (PACKAGE / "uv.lock").is_file()
    for distribution in (
        "docling",
        "docling-core",
        "docling-parse",
        "docling-ibm-models",
        "pydantic",
        "pypdfium2",
        "rapidocr",
        "torch",
    ):
        assert distribution in LOCK


def test_skill_has_front_matter_headings_and_tool_contrasts() -> None:
    assert SKILL.startswith("---\nname: docling\n")
    positions = [SKILL.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)
    assert "docling.extract" in SKILL
    assert "markitdown" in SKILL
    assert "pdf-ops" in SKILL


def test_readme_example_docs_and_index_list_docling() -> None:
    assert (PACKAGE / "README.md").is_file()
    pdf_path = PACKAGE / "examples" / "report.pdf"
    assert pdf_path.is_file()
    pdf_bytes = pdf_path.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")
    for expected in (
        b"Quarterly Financial Summary",
        b"Regional Performance",
        b"Region",
        b"Q1 Revenue",
        b"North",
        b"South",
    ):
        assert expected in pdf_bytes
    assert EXAMPLE["capability"] == "docling.extract"
    assert set(EXAMPLE["inputs"]) >= {"source", "name"}
    doc_text = (ROOT / "docs" / "docling.md").read_text(encoding="utf-8")
    assert "docling.extract" in doc_text
    assert "markitdown" in doc_text
    assert "pdf-ops" in doc_text
    root_readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "| text | docling |" in root_readme
    assert root_readme.index("| text | markitdown |") < root_readme.index("| text | docling |")
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "docling" in names
    assert names.index("markitdown") + 1 == names.index("docling")
