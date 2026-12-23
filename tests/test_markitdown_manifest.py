"""The markitdown manifest, skill, lock and docs: the static contract.

The package converts docx, xlsx and pptx to Markdown on CPU with the
pinned MarkItDown distribution — no model, no GPU — so these tests pin
the manifest fields, the MIT licence row, the office extras, the skill
shape, the lockfile and the docs a person reads.
"""

from __future__ import annotations

import re
import tomllib
import zipfile
from pathlib import Path
from typing import Any

from facet_registry import facet_capability

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "markitdown"
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
PYPROJECT: dict[str, Any] = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
LOCK = (PACKAGE / "uv.lock").read_text(encoding="utf-8")
INDEX = (ROOT / "index.toml").read_text(encoding="utf-8")
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
EXAMPLE = tomllib.loads((PACKAGE / "examples" / "convert.toml").read_text(encoding="utf-8"))
PINNED = "markitdown[docx,pptx,xlsx]==0.1.10"
SUMMARY_LIMIT = 200


def test_manifest_identity_and_text_facet() -> None:
    assert MANIFEST["name"] == "markitdown"
    assert MANIFEST["facet"] == "text"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["tool_name"] == "MarkItDown"
    assert "models" not in MANIFEST


def test_engine_is_cpu_only_python_env() -> None:
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    requirements = MANIFEST["requirements"]
    assert requirements["gpu"] is False
    assert requirements["ram_gb"] == 1
    assert requirements["exclusive"] is False
    assert requirements["platforms"] == ["linux"]


def test_licenses_record_mit_for_markitdown() -> None:
    licenses = {entry["subject"]: entry["spdx"] for entry in MANIFEST["licenses"]}
    assert licenses["MarkItDown"] == "MIT"
    assert licenses["mammoth"] == "BSD-2-Clause"
    assert licenses["python-pptx"] == "MIT"
    assert licenses["openpyxl"] == "MIT"
    assert licenses["pandas"] == "BSD-3-Clause"
    assert licenses["lxml"] == "BSD-3-Clause"


def test_convert_capability_shape() -> None:
    capability = MANIFEST["capabilities"]["convert"]
    loaded = facet_capability("markitdown.convert")
    assert loaded.kind == "document"
    assert loaded.viewer == "document"
    assert capability["kind"] == "document"
    assert capability["preview"] == {"viewer": "document"}
    assert len(capability["summary"]) <= SUMMARY_LIMIT
    assert len(capability["i18n"]["es"]["summary"]) <= SUMMARY_LIMIT
    inputs = capability["inputs"]
    assert set(inputs) == {"source", "name"}
    assert inputs["source"]["type"] == "path"
    assert inputs["source"]["required"] is True
    assert inputs["name"]["type"] == "string"
    assert inputs["name"]["required"] is True
    assert NAME_RE.pattern == inputs["name"]["pattern"]


def test_pyproject_pins_markitdown_with_office_extras() -> None:
    assert PYPROJECT["project"]["name"] == "facet-markitdown"
    assert PYPROJECT["project"]["requires-python"] == ">=3.12,<3.13"
    assert PYPROJECT["tool"]["uv"] == {"package": False}
    assert PYPROJECT["project"]["license"] == "MIT"
    assert PYPROJECT["project"]["dependencies"] == [PINNED]


def test_lock_exists_and_pins_office_stack() -> None:
    assert (PACKAGE / "uv.lock").is_file()
    for distribution in ("markitdown", "mammoth", "python-pptx", "openpyxl", "pandas", "lxml"):
        assert distribution in LOCK


def test_skill_has_front_matter_headings_and_capability() -> None:
    assert SKILL.startswith("---\nname: markitdown\n")
    positions = [SKILL.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)
    assert "markitdown.convert" in SKILL


def test_readme_example_docs_and_index_list_markitdown() -> None:
    assert (PACKAGE / "README.md").is_file()
    assert (PACKAGE / "examples" / "report.docx").is_file()
    with zipfile.ZipFile(PACKAGE / "examples" / "report.docx") as archive:
        assert "word/document.xml" in archive.namelist()
    assert EXAMPLE["capability"] == "markitdown.convert"
    assert set(EXAMPLE["inputs"]) == {"source", "name"}
    doc_text = (ROOT / "docs" / "markitdown.md").read_text(encoding="utf-8")
    assert "markitdown.convert" in doc_text
    assert "| text | markitdown |" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert 'name = "markitdown"' in INDEX
