"""The pronunciation lexicon: written words and how the voice should say them.

Each voice owns one TOML file under ``lexicon/`` (``<voice>.toml``), mapping
a word as written to its phonetic spelling (``"LaTeX" = "latej"``). The
runner applies a voice's entries to every clip's text before synthesis, so
proper nouns and technical terms reach the engine already spelled as spoken.
Words with no entry pass through intact: the file only overrides what it
names. Entries are user data, not manifest: a voice with no file simply has
no overrides.

Requires: stdlib.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

#: The directory beside this module holding one ``<voice>.toml`` per voice.
LEXICON_DIR = Path(__file__).resolve().parent / "lexicon"


def words(value: object) -> list[str]:
    """The piece's ``lexicon-words`` as a string list, default empty."""
    if not isinstance(value, list) or any(not isinstance(word, str) for word in value):
        raise ValueError("lexicon-words must be a list of strings")
    return list(value)


def load(voice: str) -> dict[str, str]:
    """One voice's entries: written word to phonetic spelling.

    A voice with no file has no entries. A broken TOML file or a non-string
    value fails with ``ValueError`` (the core publishes it as
    ``invalid_input``, like the other ``_clips`` refusals).
    """
    path = LEXICON_DIR / f"{voice}.toml"
    if not path.is_file():
        return {}
    try:
        parsed = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"{path.name}: the lexicon does not parse ({exc})") from None
    entries: dict[str, str] = {}
    for written, phonetic in parsed.items():
        word = str(written)
        if not word.strip():
            raise ValueError(f"{path.name}: an entry names no written word")
        if not isinstance(phonetic, str):
            raise ValueError(f"{path.name}: entry {word!r} must map to a string")
        entries[word] = phonetic
    return entries


def check(declared: list[str], entries: dict[str, str], voice: str) -> None:
    """Every declared word must have an entry for this voice.

    A declared word the file does not name fails with ``ValueError`` naming
    the word and the voice (the core publishes it as ``invalid_input``),
    before any synthesis: a silent pass-through would read the word wrongly.
    """
    for word in declared:
        if word not in entries:
            raise ValueError(
                f"lexicon word {word!r} has no entry for voice {voice!r}; "
                f"add it to lexicon/{voice}.toml"
            )


def apply(text: str, entries: dict[str, str]) -> str:
    """The text with every entry's written word replaced by its spelling.

    Longest words first, and only as whole words (not inside a longer word),
    so ``facetMedia`` wins over ``facet``, ``LaTeXiano`` stays intact and
    ``C++`` or ``.NET`` still match. Words with no entry pass through
    unchanged.
    """
    if not entries:
        return text
    ordered = sorted(entries, key=len, reverse=True)
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(word) for word in ordered) + r")(?!\w)")
    return pattern.sub(lambda match: entries[match.group(0)], text)
