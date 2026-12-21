"""The lavasr skill, sources, README and example fixture checks."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "lavasr"
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
README = (PACKAGE / "README.md").read_text(encoding="utf-8")
DOC = (ROOT / "docs" / "lavasr.md").read_text(encoding="utf-8")
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200
SOURCES = PACKAGE / "skill" / "references" / "sources.md"
SOURCE_ROWS = 3
SOURCE_COLUMNS = 4
EXAMPLE = PACKAGE / "examples" / "restore.toml"


def _front_matter() -> tuple[dict[str, str], str]:
    first, second, *rest = SKILL.split("---", 2)
    assert first == "" and second.strip().startswith("name:")
    meta: dict[str, str] = {}
    for line in second.strip().splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    return meta, rest[0]


def test_the_front_matter_parses_in_the_core_format() -> None:
    meta, _body = _front_matter()
    assert meta["name"] == "lavasr"
    assert DESCRIPTION_MIN <= len(meta["description"]) <= DESCRIPTION_MAX


def test_the_four_headings_appear_in_order() -> None:
    _meta, body = _front_matter()
    positions = [body.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)


def test_the_skill_names_capability_inputs_and_licences() -> None:
    _meta, body = _front_matter()
    assert "lavasr.restore" in body
    for name in MANIFEST["capabilities"]["restore"]["inputs"]:
        assert name in body, name
    assert "Apache-2.0" in body
    assert "MIT" in body


def test_the_skill_states_cpu_only_and_contrasts_deepfilter() -> None:
    _meta, body = _front_matter()
    assert "CPU-only" in body
    assert "gpu = false" in body
    assert "deepfilter.enhance" in body
    assert "ffmpeg.normalize" in body
    assert "benchmark" not in body.lower()


def test_the_skill_has_no_lab_paths_and_ships_sources() -> None:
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


def test_the_example_piece_matches_the_manifest_and_fixture() -> None:
    data = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert data["capability"] == "lavasr.restore"
    assert EXAMPLE.stem != data["capability"]
    audio = data["inputs"]["audio"]
    assert (EXAMPLE.parent / str(audio)).is_file()
    assert re.fullmatch(r"[a-z0-9][a-z0-9-]*", str(data["inputs"]["name"]))
    assert 'audio = "voice-low.wav"' in SKILL


def test_readme_and_docs_record_pins_cpu_only_and_receipt() -> None:
    assert MANIFEST["engine"]["source"]["rev"] in README
    assert MANIFEST["models"][0]["revision"] in README
    assert "vocos==0.1.0" in README
    assert "receipt.json" in README
    assert "Apache-2.0" in README
    assert "MIT" in README
    assert "deepfilter.enhance" in README
    assert "CPU-only" in DOC
    assert "receipt.json" in DOC
    assert "deepfilter.enhance" in DOC
