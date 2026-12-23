"""The audio-separator skill, sources, README, docs, and example fixture checks."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "audio-separator"
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
README = (PACKAGE / "README.md").read_text(encoding="utf-8")
DOC = (ROOT / "docs" / "audio-separator.md").read_text(encoding="utf-8")
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200
SOURCES = PACKAGE / "skill" / "references" / "sources.md"
SOURCE_ROWS = 3
SOURCE_COLUMNS = 4
EXAMPLE = PACKAGE / "examples" / "separate.toml"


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
    assert meta["name"] == "audio-separator"
    assert DESCRIPTION_MIN <= len(meta["description"]) <= DESCRIPTION_MAX


def test_four_headings_appear_in_order() -> None:
    _meta, body = _front_matter()
    positions = [body.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)


def test_skill_names_capability_inputs_models_and_mit() -> None:
    _meta, body = _front_matter()
    assert "audio-separator.separate" in body
    for name in MANIFEST["capabilities"]["separate"]["inputs"]:
        assert name in body, name
    for model in ("bs-roformer", "mel-band-roformer", "htdemucs", "htdemucs-6s"):
        assert model in body, model
    assert "MIT" in body
    assert "SHA-256" in body
    assert "No silent downloads" in body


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
    assert data["capability"] == "audio-separator.separate"
    audio = data["inputs"]["audio"]
    assert (EXAMPLE.parent / str(audio)).is_file()
    assert re.fullmatch(r"[a-z0-9][a-z0-9-]*", str(data["inputs"]["name"]))
    assert 'audio = "mix.wav"' in SKILL


def test_readme_and_docs_record_pins_sha256_and_mit() -> None:
    for text in (README, DOC):
        assert "SHA-256" in text
        assert "MIT" in text
        assert "download_file_if_not_exists" in text
        assert "bs-roformer" in text
        assert "mel-band-roformer" in text
        assert "htdemucs" in text
        assert "htdemucs-6s" in text
