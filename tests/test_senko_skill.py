"""The senko skill, sources, README, docs, and example piece: the no-overlap limit is stated."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "senko"
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
README = (PACKAGE / "README.md").read_text(encoding="utf-8")
DOC = (ROOT / "docs" / "senko.md").read_text(encoding="utf-8")
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200
SOURCES = PACKAGE / "skill" / "references" / "sources.md"
SOURCE_ROWS = 3
SOURCE_COLUMNS = 4
EXAMPLE = PACKAGE / "examples" / "diarize.toml"
NO_OVERLAP = "one segment with `overlap = true`"


def _front_matter() -> tuple[dict[str, str], str]:
    first, second, *rest = SKILL.split("---", 2)
    assert first == "" and second.strip().startswith("name:")
    meta: dict[str, str] = {}
    for line in second.strip().splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    return meta, rest[0]


def test_front_matter_matches_core_format() -> None:
    meta, _body = _front_matter()
    assert meta["name"] == "senko"
    assert DESCRIPTION_MIN <= len(meta["description"]) <= DESCRIPTION_MAX


def test_four_headings_appear_in_order() -> None:
    _meta, body = _front_matter()
    positions = [body.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)


def test_skill_names_capability_inputs_outputs_and_mit() -> None:
    _meta, body = _front_matter()
    assert "senko.diarize" in body
    for name in MANIFEST["capabilities"]["diarize"]["inputs"]:
        assert name in body, name
    for output in ("<name>.json", "<name>.rttm", "MIT"):
        assert output in body, output


def test_skill_states_the_no_overlap_limit() -> None:
    _meta, body = _front_matter()
    assert NO_OVERLAP in body
    assert "never split" in body
    assert "`MIXED`" in body
    assert "Do not read" in body


def test_skill_has_no_lab_paths_and_ships_sources() -> None:
    _meta, body = _front_matter()
    assert "/home/jheisonmblivecom" not in SKILL
    assert "references/sources.md" in body
    assert SOURCES.is_file()
    rows = [
        line
        for line in SOURCES.read_text(encoding="utf-8").splitlines()
        if line.startswith("| https://")
    ]
    assert len(rows) == SOURCE_ROWS
    for row in rows:
        cells = [cell.strip() for cell in row.strip("|").split("|")]
        assert len(cells) == SOURCE_COLUMNS
        assert cells[3], row


def test_example_piece_matches_manifest_and_fixture() -> None:
    data = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert data["capability"] == "senko.diarize"
    audio = data["inputs"]["audio"]
    assert (EXAMPLE.parent / str(audio)).is_file()
    assert 'audio = "two-speaker.wav"' in SKILL


def test_readme_and_docs_state_the_limit_and_mit() -> None:
    assert "No overlap support" in README
    assert "**not** split" in DOC
    for text in (README, DOC):
        assert "overlap = true" in text
        assert "MIXED" in text
        assert "MIT" in text
