"""The stock skill teaches the search, the fetch and their authentication.

The skill is the only place an agent learns the package, so these tests
pin what a person reads: the front matter, the headings the core expects
in order, both capability ids, the authentication section (what the user
stores and where, the exact secret names and commands, the doctor
confirmation, the usual failures), and the promise that no example or
skill text carries a secret value.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "stock"
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
SOURCES = (PACKAGE / "skill" / "references" / "sources.md").read_text(encoding="utf-8")
HEADINGS = (
    "## When to use",
    "## Pieces",
    "## Authentication",
    "## Judging the result",
    "## Pitfalls",
)
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200


def _body() -> str:
    _first, _second, body = SKILL.split("---", 2)
    return body


def test_the_front_matter_parses_in_the_core_format() -> None:
    first, second, _rest = SKILL.split("---", 2)
    assert first == ""
    frontmatter = second.strip().splitlines()
    assert "name: stock" in frontmatter
    description = next(
        line.removeprefix("description:").strip()
        for line in frontmatter
        if line.startswith("description:")
    )
    assert DESCRIPTION_MIN <= len(description) <= DESCRIPTION_MAX


def test_the_headings_appear_in_order() -> None:
    body = _body()
    positions = [body.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)


def test_the_body_names_both_capabilities_and_the_piece() -> None:
    body = _body()
    assert "stock.search" in body
    assert "stock.fetch" in body
    for token in ("query", "kind", "orientation", "remote-id", "accepted-by"):
        assert token in body, token


def test_the_auth_section_names_secrets_commands_and_confirmation() -> None:
    body = _body()
    assert "## Authentication" in body
    assert "pexels-api-key" in body and "pixabay-api-key" in body
    assert "facet secret set stock pexels-api-key" in body
    assert "facet secret set stock pixabay-api-key" in body
    assert "facet doctor stock" in body


def test_the_sources_file_names_both_provider_docs() -> None:
    assert "pexels.com/api" in SOURCES
    assert "pixabay.com/api" in SOURCES


def test_no_example_or_skill_text_carries_a_secret_value() -> None:
    for example in ("search", "fetch"):
        piece = tomllib.loads(
            (PACKAGE / "examples" / f"{example}.toml").read_text(encoding="utf-8")
        )
        values = " ".join(str(value) for value in piece["inputs"].values())
        assert "api-key" not in values
    assert re.search(r"secret set stock [a-z-]+ [^`\s]", SKILL) is None
