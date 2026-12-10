"""The whisper skill teaches the capability, all three models, and CPU-only pull."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "whisper"
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
README = (PACKAGE / "README.md").read_text(encoding="utf-8")
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200


def _front_matter() -> tuple[dict[str, str], str]:
    first, second, body = SKILL.split("---", 2)
    assert first == ""
    meta: dict[str, str] = {}
    for line in second.strip().splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    return meta, body


def test_front_matter_matches_core_format() -> None:
    meta, _body = _front_matter()
    assert meta["name"] == "whisper"
    assert DESCRIPTION_MIN <= len(meta["description"]) <= DESCRIPTION_MAX


def test_four_headings_appear_in_order() -> None:
    _meta, body = _front_matter()
    positions = [body.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)


def test_skill_lists_the_three_models_small_default_and_piece_pull() -> None:
    _meta, body = _front_matter()
    assert "whisper.transcribe" in body
    for model in ("small", "medium", "large-v3"):
        assert model in body, model
    assert "default" in body
    assert "facet pull whisper" in body
    assert "the model the piece asks for" in body


def test_readme_documents_the_three_models_and_requirements() -> None:
    for entry in MANIFEST["models"]:
        assert entry["id"] in README
    assert "6 GB RAM" in README
    assert "6 GB disk" in README
    assert "no GPU" in README
