"""The typst skill, references, package README, and bundled offline examples."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "typst"
EXAMPLES = PACKAGE / "examples"
REFERENCES = PACKAGE / "skill" / "references"
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
README = (PACKAGE / "README.md").read_text(encoding="utf-8")
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))

HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200
REFERENCE_RE = re.compile(r"references/([a-z0-9][a-z0-9-]*)\.md")
CAPABILITY_EXAMPLES = {
    "typst.document": "report",
    "typst.plot": "plot",
    "typst.slides": "slides",
}


def _front_matter() -> tuple[dict[str, str], str]:
    first, second, *rest = SKILL.split("---", 2)
    assert first == "" and second.strip().startswith("name:")
    meta: dict[str, str] = {}
    for line in second.strip().splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    return meta, rest[0]


def test_skill_front_matter_and_headings_order() -> None:
    meta, body = _front_matter()
    assert meta["name"] == "typst"
    assert DESCRIPTION_MIN <= len(meta["description"]) <= DESCRIPTION_MAX
    assert "\n" not in meta["description"]
    positions = [body.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)


def test_skill_teaches_capabilities_ecosystems_and_no_chromium() -> None:
    _, body = _front_matter()
    for capability, spec in MANIFEST["capabilities"].items():
        assert f"typst.{capability}" in body
        for field in spec["inputs"]:
            assert field in body, f"{capability}.{field}"
    assert "Lilaq" in body
    assert "Touying" in body
    assert "no Chromium" in body
    assert "TYPST_PACKAGE_CACHE_PATH" in body


def test_cited_references_exist_and_document_build_and_licenses() -> None:
    _, body = _front_matter()
    cited = set(REFERENCE_RE.findall(body))
    assert cited == {"build", "sources"}
    for name in cited:
        path = REFERENCES / f"{name}.md"
        assert path.is_file() and path.stat().st_size > 0
    build_text = (REFERENCES / "build.md").read_text(encoding="utf-8")
    assert "TYPST_BIN" in build_text
    assert ".sha256" in build_text
    assert "typst compile" in build_text
    assert "TYPST_PACKAGE_CACHE_PATH" in build_text
    sources_text = (REFERENCES / "sources.md").read_text(encoding="utf-8")
    for subject in ("Typst", "Lilaq", "Touying", "pypdfium2", "Pillow"):
        assert subject in sources_text


def test_readme_documents_capabilities_and_examples() -> None:
    for capability, stem in CAPABILITY_EXAMPLES.items():
        assert capability in README
        assert f"examples/{stem}.toml" in README
    assert "0.15.1" in README
    assert "no chromium" in README.lower()


def test_examples_are_runnable_and_offline() -> None:
    _, body = _front_matter()
    for capability, stem in CAPABILITY_EXAMPLES.items():
        toml_path = EXAMPLES / f"{stem}.toml"
        typ_path = EXAMPLES / f"{stem}.typ"
        assert toml_path.is_file() and typ_path.is_file()
        assert f"examples/{stem}.toml" in body
        parsed = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        assert parsed["capability"] == capability
        assert parsed["inputs"]["main"] == f"{stem}.typ"
        assert parsed["inputs"]["name"] == stem
        typ_source = typ_path.read_text(encoding="utf-8")
        assert "@preview/" not in typ_source
