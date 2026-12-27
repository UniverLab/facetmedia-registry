"""The cohere-transcribe skill teaches both capabilities, the two models, and the CPU-only pull."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "cohere-transcribe"
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
README = (PACKAGE / "README.md").read_text(encoding="utf-8")
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200
LANGUAGES = ["ar", "de", "el", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh"]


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
    assert meta["name"] == "cohere-transcribe"
    assert DESCRIPTION_MIN <= len(meta["description"]) <= DESCRIPTION_MAX


def test_four_headings_appear_in_order() -> None:
    _meta, body = _front_matter()
    positions = [body.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)


def test_skill_lists_both_capabilities_and_the_piece_pull() -> None:
    _meta, body = _front_matter()
    assert "cohere-transcribe.transcribe" in body
    assert "cohere-transcribe.align" in body
    assert "facet pull cohere-transcribe" in body
    assert "the model the piece asks for" in body


def test_skill_names_both_models_and_the_default() -> None:
    _meta, body = _front_matter()
    assert "nano" in body
    assert "large" in body
    assert "default" in body
    assert "450M" in body


def test_skill_names_all_fourteen_languages() -> None:
    _meta, body = _front_matter()
    for code in LANGUAGES:
        assert f"`{code}`" in body, code


def test_skill_names_the_only_threshold() -> None:
    _meta, body = _front_matter()
    assert "0.10" in body
    assert "no per-segment confidence" in body


def test_readme_names_both_models_and_the_requirements() -> None:
    for entry in MANIFEST["models"]:
        assert entry["id"] in README
    for code in LANGUAGES:
        assert f"`{code}`" in README, code
    assert "12 GB RAM" in README
    assert "Apache-2.0" in README
    assert "no GPU" in README
    assert "float32" in README
    assert "CPU" in README


def test_readme_states_no_speed_figures() -> None:
    assert "real-time" not in README.lower()
    assert "x realtime" not in README.lower()
