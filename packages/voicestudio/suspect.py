"""The second listener: words both transcribers miss.

``voicestudio`` verifies every clip by transcribing it with faster-whisper
``small`` and measuring the word error rate. That single hearing misses a
real failure the Novena gate caught with two listeners: a word the clip
says wrongly can still pass when one listener repairs it. So each clip is
also transcribed with faster-whisper ``medium`` (CPU, int8, loaded once
per run like ``small``), and a word of the clip's text missed by *both*
listeners is suspect.

The comparison folds each word (accents off, sound-alike spellings equal
in Latin American Spanish) and aligns the text words against each
listener's heard words as sequences; a run of text words and a run of
heard words whose folded letters joined are equal does not count as a
miss (``muelle mente`` heard as ``muellemente``). Every other unmatched
text word is a miss, with what was heard in its place or ``(nada)``.

Its limit: a listener repairs a word it knows said with a single wrong
sound (``nijilismo`` heard as ``nihilismo`` by both), so a clip that
passes is not proof of a correct pronunciation.

Requires: stdlib, ``textnorm`` (``facet_lib`` at pull time).
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any, NamedTuple

from facet_lib import textnorm  # noqa: E402

#: What an unmatched text word reports when its block heard nothing.
NOTHING_HEARD = "(nada)"
#: The largest digit ``fold_word`` spells as its Spanish word (0 to 10).
_MAX_SPELLED_DIGIT = 10

#: ``fold_word`` drops an ``h`` unless it follows a ``c`` (``ch`` stays).
_H_AFTER_C = re.compile(r"(?<!c)h")
#: ``fold_word`` softens a ``c`` before ``e`` or ``i`` to ``s`` (``casa`` stays).
_C_BEFORE_E_I = re.compile(r"c(?=[ei])")
#: ``fold_word`` collapses runs of one letter after the sound rules ran.
_REPEATED_LETTER = re.compile(r"(.)\1+")


def fold_word(word: str) -> str:
    """One word folded to its Latin American Spanish sound.

    Lower case, accents removed, only ``a`` to ``z`` and ``0`` to ``9``
    kept, a lone digit 0 to 10 spelled as its Spanish word, then the
    spellings that sound the same made equal: an ``h`` not after ``c``
    dropped, ``ll`` to ``y``, ``z`` to ``s``, ``v`` to ``b``, ``c``
    before ``e`` or ``i`` to ``s``, and repeated letters collapsed.
    """
    folded = unicodedata.normalize("NFKD", word.lower())
    folded = "".join(char for char in folded if not unicodedata.combining(char))
    folded = "".join(char for char in folded if "a" <= char <= "z" or "0" <= char <= "9")
    if folded.isdigit() and int(folded) <= _MAX_SPELLED_DIGIT:
        folded = textnorm.UNITS[int(folded)]
    folded = _H_AFTER_C.sub("", folded)
    folded = folded.replace("ll", "y")
    folded = folded.replace("z", "s").replace("v", "b")
    folded = _C_BEFORE_E_I.sub("s", folded)
    return _REPEATED_LETTER.sub(r"\1", folded)


def misses(reference: list[str], heard: list[str]) -> list[dict[str, Any]]:
    """Every reference word one listener missed, in text order.

    Both sequences are folded and aligned; a maximal run of non-``ok``
    rows whose folded text letters joined equal its folded heard letters
    joined counts as matched, every other unmatched text word is a miss
    carrying its 1-based ``position``, its ``word`` as written, and what
    was heard in its place (``(nada)`` when the run heard nothing).
    """
    folded_ref = [fold_word(word) for word in reference]
    folded_heard = [fold_word(word) for word in heard]
    rows = textnorm.align(folded_ref, folded_heard)
    found: list[dict[str, Any]] = []
    ref_pos = 0
    hyp_pos = 0
    block_ref: list[tuple[int, str]] = []
    block_heard: list[str] = []
    for row in rows:
        if row["op"] == "ok":
            found.extend(_close_block(block_ref, block_heard))
            block_ref = []
            block_heard = []
            ref_pos += 1
            hyp_pos += 1
            continue
        if row["ref"] is not None:
            block_ref.append((ref_pos, reference[ref_pos]))
            ref_pos += 1
        if row["hyp"] is not None:
            block_heard.append(heard[hyp_pos])
            hyp_pos += 1
    found.extend(_close_block(block_ref, block_heard))
    return found


def _close_block(block_ref: list[tuple[int, str]], block_heard: list[str]) -> list[dict[str, Any]]:
    """One non-``ok`` run's misses, or nothing when the run matched."""
    if not block_ref:
        return []
    joined_ref = "".join(fold_word(word) for _, word in block_ref)
    joined_heard = "".join(fold_word(word) for word in block_heard)
    if joined_ref == joined_heard:
        return []
    heard = " ".join(block_heard) if block_heard else NOTHING_HEARD
    return [
        {"word": word, "position": position + 1, "heard": heard} for position, word in block_ref
    ]


class Hearing(NamedTuple):
    """What the two listeners reported for one attempt."""

    transcript: str  # small's transcript; the record and the WER use it
    score: float
    suspects: list[dict[str, Any]]


def transcribe(model: Any, path: Path, language: str) -> str:
    """One listener's transcript: beam 5 with VAD, one space-joined string."""
    segments, _info = model.transcribe(str(path), language=language, beam_size=5, vad_filter=True)
    return " ".join(segment.text.strip() for segment in segments).strip()


def transcribe_pair(small: Any, medium: Any, path: Path, language: str) -> tuple[str, str]:
    """Both listeners' transcripts: small first, then medium, same settings."""
    return transcribe(small, path, language), transcribe(medium, path, language)


def reason(miss: dict[str, Any]) -> str:
    """One suspect word's failure reason, naming what each listener heard."""
    return (
        f"suspect word «{miss['word']}» (word {miss['position']}): "
        f"small heard «{miss['small']}», medium heard «{miss['medium']}»"
    )


def reasons(found: list[dict[str, Any]]) -> str:
    """Every suspect word's reason, joined for the failure message."""
    return "; ".join(reason(miss) for miss in found)


def accepted_words(value: object) -> list[str]:
    """The piece's ``accepted-words`` as a string list, default empty."""
    if not isinstance(value, list) or any(not isinstance(word, str) for word in value):
        raise ValueError("accepted-words must be a list of strings")
    return list(value)


def suspect_words(
    text: str,
    small_transcript: str,
    medium_transcript: str,
    accepted: list[str],
    language: str,
) -> list[dict[str, Any]]:
    """The text words both listeners missed, in text order.

    A word is suspect when ``misses`` finds it unmatched in both
    transcripts and its folded form is not in ``accepted`` (the piece's
    ``accepted-words``: the words the person already heard and accepted).
    Each entry carries the ``word`` as written, its 1-based ``position``,
    and what each listener heard in its place (``small``, ``medium``).
    """
    reference = textnorm.words(text, language)
    small = textnorm.words(small_transcript, language)
    medium = textnorm.words(medium_transcript, language)
    kept = {fold_word(word) for word in accepted}
    small_misses = {miss["position"]: miss for miss in misses(reference, small)}
    medium_misses = {miss["position"]: miss for miss in misses(reference, medium)}
    suspects: list[dict[str, Any]] = []
    for position in sorted(set(small_misses) & set(medium_misses)):
        small_miss = small_misses[position]
        medium_miss = medium_misses[position]
        if fold_word(str(small_miss["word"])) in kept:
            continue
        suspects.append(
            {
                "word": small_miss["word"],
                "position": position,
                "small": small_miss["heard"],
                "medium": medium_miss["heard"],
            }
        )
    return suspects
