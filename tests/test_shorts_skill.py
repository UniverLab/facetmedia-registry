"""The shorts skill teaches the one capability and its editorial rules.

The skill is the only place an agent learns the package, so these tests
pin what a person reads: the front matter and the four headings the
core requires in order, the capability id ``shorts.render``, the
script/segments shapes, the ducking rule, the guard token, and the
references file behind them.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "shorts"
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
    assert "name: shorts" in frontmatter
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


def test_the_body_names_the_capability_and_the_inputs() -> None:
    body = _body()
    assert "shorts.render" in body
    for term in ("script", "segments", "narration", "media", "music", "duck-db", "name"):
        assert term in body, term


def test_the_body_teaches_the_guard_and_the_outputs() -> None:
    body = _body()
    assert "E_SHORT_TOO_LONG" in body
    assert "2000" in body
    assert "1080x1920" in body
    assert "cover" in body
    assert ".facet.json" in body
    assert ".words.json" in body


def test_the_references_file_exists_behind_the_skill() -> None:
    assert (PACKAGE / "skill" / "references" / "sources.md").is_file()
