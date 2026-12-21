"""The d2 skill, package README, and bundled offline fixtures.

Checks the skill front matter and section order, that it teaches the single
diagram capability with its inputs and the hardcoded ELK engine, that the
four .d2 fixtures structurally parse as their kinds without network
references, and that the README documents the capability and fixtures.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "d2"
EXAMPLES = PACKAGE / "examples"
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
README = (PACKAGE / "README.md").read_text(encoding="utf-8")
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))

HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200
FIXTURE_MARKERS = {
    "arch": ("shape:", "->"),
    "sequence": ("layout: sequence", "->"),
    "class": ("shape: class", "->"),
    "er": ("shape: sql-table", "constraint: primary-key"),
}
BANNED_ENGINE = "tala"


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
    assert meta["name"] == "d2"
    assert DESCRIPTION_MIN <= len(meta["description"]) <= DESCRIPTION_MAX
    assert "\n" not in meta["description"]
    positions = [body.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)


def test_skill_teaches_capability_inputs_and_offline_elk() -> None:
    _, body = _front_matter()
    assert "d2.diagram" in body
    for field in MANIFEST["capabilities"]["diagram"]["inputs"]:
        assert field in body, field
    assert "--layout elk" in body
    assert "ELK" in body
    assert "no browser" in body
    assert "D2_BIN" in body
    assert "D2_HOME" in body
    assert "scratch" in body


def test_skill_examples_parse_as_their_kinds_and_stay_offline() -> None:
    _, body = _front_matter()
    for stem, markers in FIXTURE_MARKERS.items():
        path = EXAMPLES / f"{stem}.d2"
        assert path.is_file() and path.stat().st_size > 0
        assert f"examples/{stem}.d2" in body
        text = path.read_text(encoding="utf-8")
        assert text.count("{") == text.count("}"), stem
        for marker in markers:
            assert marker in text, f"{stem}: missing {marker!r}"
        assert "http" not in text.lower(), f"{stem}: fixture must not fetch"
        assert BANNED_ENGINE not in text.lower(), stem


def test_example_pieces_tag_the_capability_and_resolve_their_sources() -> None:
    inputs_spec = MANIFEST["capabilities"]["diagram"]["inputs"]
    for stem in FIXTURE_MARKERS:
        piece = EXAMPLES / f"{stem}.toml"
        assert piece.is_file()
        data = tomllib.loads(piece.read_text(encoding="utf-8"))
        assert data["capability"] == "d2.diagram"
        inputs = data["inputs"]
        assert inputs["source"] == f"{stem}.d2"
        assert (EXAMPLES / inputs["source"]).is_file()
        assert inputs["name"] == stem
        assert inputs["format"] in inputs_spec["format"]["values"]


def test_readme_documents_capability_fixtures_and_engine() -> None:
    assert "d2.diagram" in README
    for stem in FIXTURE_MARKERS:
        assert f"examples/{stem}.d2" in README
        assert f"examples/{stem}.toml" in README
    assert "0.12.0" in README
    assert "ELK" in README
    assert "MPL-2.0" in README
    assert "offline" in README.lower()


def test_skill_and_readme_name_no_banned_engine() -> None:
    for text, label in ((SKILL, "SKILL.md"), (README, "README.md")):
        assert BANNED_ENGINE not in text.lower(), label
