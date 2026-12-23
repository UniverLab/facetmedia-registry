"""The qwen3tts skill teaches the capability and its consent rule.

The skill is the only place an agent learns the package, so these tests
pin what a person reads: the front matter and the four headings the core
requires in order, the capability id, and the cloning consent section —
whose voice may be cloned, and that the receipt records the source.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "qwen3tts"
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200


def _body() -> str:
    _first, _second, body = SKILL.split("---", 2)
    return body


def test_the_front_matter_parses_in_the_core_format() -> None:
    first, second, _rest = SKILL.split("---", 2)
    assert first == ""
    frontmatter = second.strip().splitlines()
    assert "name: qwen3tts" in frontmatter
    description = next(
        line.removeprefix("description:").strip()
        for line in frontmatter
        if line.startswith("description:")
    )
    assert DESCRIPTION_MIN <= len(description) <= DESCRIPTION_MAX


def test_the_four_headings_appear_in_order() -> None:
    body = _body()
    positions = [body.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)


def test_the_body_names_the_capability_and_both_languages() -> None:
    body = _body()
    assert "qwen3tts.speak" in body
    assert "examples/es.toml" in body
    assert "examples/en.toml" in body


def test_the_consent_section_names_who_may_be_cloned() -> None:
    body = _body().lower()
    assert "consent" in body
    assert "owner" in body
    assert "receipt" in body
    assert "source" in body
    assert "ref-audio" in _body()
    assert "ref-text" in _body()
