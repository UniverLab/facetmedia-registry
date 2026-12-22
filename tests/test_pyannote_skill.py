"""The pyannote skill, sources, README, docs, and example pieces: the gated model is stated."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "pyannote"
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
README = (PACKAGE / "README.md").read_text(encoding="utf-8")
DOC = (ROOT / "docs" / "pyannote.md").read_text(encoding="utf-8")
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200
SOURCES = PACKAGE / "skill" / "references" / "sources.md"
SOURCE_ROWS = 7
SOURCE_COLUMNS = 4
EXAMPLE = PACKAGE / "examples" / "diarize.toml"
CROSS_EXAMPLE = PACKAGE / "examples" / "cross-whisper.toml"
REPO = "pyannote/speaker-diarization-community-1"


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
    assert meta["name"] == "pyannote"
    assert DESCRIPTION_MIN <= len(meta["description"]) <= DESCRIPTION_MAX


def test_four_headings_appear_in_order() -> None:
    _meta, body = _front_matter()
    positions = [body.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)


def test_skill_names_capability_inputs_outputs_and_model() -> None:
    _meta, body = _front_matter()
    assert "pyannote.diarize" in body
    for name in MANIFEST["capabilities"]["diarize"]["inputs"]:
        assert name in body, name
    for output in ("<name>.json", "<name>.rttm", "utterances"):
        assert output in body, output
    assert REPO in body


def test_skill_states_the_gated_model_terms_and_exclusive_rule() -> None:
    _meta, body = _front_matter()
    assert "gated_access" in body
    assert "hf-token" in body
    assert "exclusive" in body
    assert "refused" in body
    assert "CC-BY-4.0" in body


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


def test_example_pieces_match_manifest_and_fixture() -> None:
    data = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert data["capability"] == "pyannote.diarize"
    audio = data["inputs"]["audio"]
    assert (EXAMPLE.parent / str(audio)).is_file()
    assert 'audio = "two-speaker.wav"' in SKILL
    cross = tomllib.loads(CROSS_EXAMPLE.read_text(encoding="utf-8"))
    assert cross["inputs"]["mode"] == "exclusive"
    assert (CROSS_EXAMPLE.parent / str(cross["inputs"]["transcript"])).is_file()


def test_readme_and_docs_state_the_gated_terms_and_mit_code() -> None:
    for text in (README, DOC):
        assert REPO in text
        assert "hf-token" in text
        assert "MIT" in text
        assert "CC-BY-4.0" in text
    assert "exclusive" in README
    assert "min_word_attribution" in DOC
