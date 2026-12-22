"""The unlimited-svg skill teaches semantic vectorization vs vtracer.

The skill is the only place an agent learns the package, so these tests
pin what a person reads: the front matter and the four headings the core
requires in order, the capability id ``unlimited-svg.vectorize``, the
comparison table separating semantic vectorization (explicit per call)
from ``vtracer`` (default for clean geometric input), and the sources
file naming Unlimited-SVG and MIT.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "unlimited-svg"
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
    assert "name: unlimited-svg" in frontmatter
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


def test_the_body_names_the_capability_and_editability_checks() -> None:
    body = _body()
    assert "unlimited-svg.vectorize" in body
    for token in ("image", "name", "verify", "path_count", "text_count", "group_count", "MIT"):
        assert token in body, token


def test_the_skill_distinguishes_semantic_vectorization_from_vtracer() -> None:
    body = _body()
    lower = body.lower()
    assert "| method | capability |" in lower
    assert "vtracer.trace" in body
    assert "semantic" in lower
    assert "default" in lower
    assert "explicit" in lower
    assert "geometric" in lower


def test_the_sources_file_exists_and_names_unlimited_svg_and_mit() -> None:
    sources = PACKAGE / "skill" / "references" / "sources.md"
    assert sources.is_file()
    text = sources.read_text(encoding="utf-8")
    assert "Unlimited-SVG" in text
    assert "MIT" in text
