"""The instagram user docs name every secret and input, the facet commands, and no credential."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[1]
PACKAGE = REPO / "packages" / "instagram"
PAGES = (
    REPO / "docs" / "instagram.md",
    PACKAGE / "README.md",
    PACKAGE / "skill" / "SKILL.md",
)
COMMANDS = ("facet auth login instagram", "facet doctor instagram")
LEAK_PATTERNS = (
    re.compile(r"IG[A-Za-z0-9]{40,}"),
    re.compile(r"X-Amz-Signature=[0-9a-f]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
)


def _manifest() -> dict[str, Any]:
    """The parsed package.toml of the instagram package."""
    return tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))


def _secret_names() -> list[str]:
    """Every name declared in ``[[secrets]]``."""
    return [str(entry["name"]) for entry in _manifest()["secrets"]]


def _input_keys() -> list[str]:
    """The input keys of ``capabilities.post``, nested media items included."""
    inputs = _manifest()["capabilities"]["post"]["inputs"]
    keys = list(inputs)
    keys.extend(inputs["media"]["items"])
    return keys


def _text(path: Path) -> str:
    """The text of one page, read as UTF-8."""
    return path.read_text(encoding="utf-8")


def _mentions(text: str, name: str) -> bool:
    """Whether ``name`` appears in ``text`` as a whole word or token."""
    return re.search(rf"(?<![A-Za-z0-9_-]){re.escape(name)}(?![A-Za-z0-9_-])", text) is not None


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.relative_to(REPO).as_posix())
def test_page_names_every_secret(page: Path) -> None:
    text = _text(page)
    missing = [name for name in _secret_names() if not _mentions(text, name)]
    assert missing == []


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.relative_to(REPO).as_posix())
def test_page_names_every_input_key(page: Path) -> None:
    text = _text(page)
    missing = [key for key in _input_keys() if not _mentions(text, key)]
    assert missing == []


def test_manifest_declares_the_seven_input_keys() -> None:
    assert set(_input_keys()) == {"caption", "media", "path", "alt", "story", "cover", "cover-at"}


@pytest.mark.parametrize("page", PAGES[:2], ids=lambda page: page.relative_to(REPO).as_posix())
@pytest.mark.parametrize("command", COMMANDS)
def test_docs_and_readme_name_the_auth_and_doctor_commands(page: Path, command: str) -> None:
    assert command in _text(page)


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.relative_to(REPO).as_posix())
@pytest.mark.parametrize("pattern", LEAK_PATTERNS, ids=lambda pattern: pattern.pattern)
def test_page_carries_no_credential_shape(page: Path, pattern: re.Pattern[str]) -> None:
    assert pattern.search(_text(page)) is None
