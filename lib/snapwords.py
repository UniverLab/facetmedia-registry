"""Snap cut times to whisper word boundaries: the shared ``snapwords`` module.

A ``whisper.transcribe`` sidecar (``<name>.json``) keeps every segment's
timed words under ``segments[*].words[*]`` with ``start_s`` and ``end_s``.
A cut made with ``start-s`` and ``end-s`` can follow those words instead of
fixed times: :func:`snap_times` moves each cut time to the nearest word
boundary plus a margin, so a render never clips a word in half nor leaves a
sliver of silence behind it.

Stdlib only: the packages copy this file into their environment as
``facet_lib.snapwords`` and ``tests/test_snapwords.py`` imports it with no
package environment at all.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

#: The manifest's ``snap-margin-s`` default: the breathing room kept around a word.
DEFAULT_MARGIN_S: Final[float] = 0.08
#: Digits a snapped time keeps, so a record never carries float noise.
TIME_DECIMALS: Final[int] = 3


def load_words(path: Path) -> list[dict[str, float]]:
    """Every timed word of a whisper sidecar, sorted by ``start_s``.

    Refuses a file that is not a whisper sidecar and one that carries no word
    timings, so a piece never snaps against a JSON that means something else.
    """
    try:
        data: Any = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path}: not a whisper sidecar ({exc})") from None
    if not isinstance(data, Mapping) or not isinstance(data.get("segments"), list):
        raise ValueError(f"{path}: not a whisper sidecar")
    words = _timed_words(data["segments"])
    if not words:
        raise ValueError(f"{path}: no word timings")
    words.sort(key=lambda word: (word["start_s"], word["end_s"]))
    return words


def _timed_words(segments: Sequence[Any]) -> list[dict[str, float]]:
    """Every word under the segments that carries both ``start_s`` and ``end_s``."""
    words: list[dict[str, float]] = []
    for segment in segments:
        if not isinstance(segment, Mapping):
            raise ValueError("not a whisper sidecar: a segment is not an object")
        items = segment.get("words")
        if not isinstance(items, list):
            continue
        for word in items:
            if not isinstance(word, Mapping):
                continue
            start_s = word.get("start_s")
            end_s = word.get("end_s")
            if _is_time(start_s) and _is_time(end_s):
                words.append(
                    {
                        "start_s": round(float(start_s), TIME_DECIMALS),
                        "end_s": round(float(end_s), TIME_DECIMALS),
                    }
                )
    return words


def _is_time(value: Any) -> bool:
    """Whether ``value`` is a finite number a timestamp can be built from."""
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def snap_times(
    start_s: float | None,
    end_s: float | None,
    words: Sequence[Mapping[str, float]],
    margin_s: float = DEFAULT_MARGIN_S,
) -> tuple[float | None, float | None]:
    """The cut times after snapping each to a word boundary plus ``margin_s``.

    ``start_s`` follows the first word that ends after it: when it falls within
    the margin after that word's start, the cut moves to ``word.start - margin``
    (never below zero). ``end_s`` follows the last word that starts before it:
    when it falls within the margin before that word's end, the cut moves to
    ``word.end + margin``. A time in a silence longer than the margin keeps its
    value. A cut that snaps to start at or after its end is refused.
    """
    if start_s is None and end_s is None:
        raise ValueError("snap-words needs start-s or end-s to snap")
    margin = float(margin_s)
    start = _snap_start(start_s, words, margin) if start_s is not None else None
    end = _snap_end(end_s, words, margin) if end_s is not None else None
    if start is not None and end is not None and start >= end:
        raise ValueError(f"snap-words: the snapped cut {start:g}..{end:g} is empty")
    return start, end


def _snap_start(start_s: float, words: Sequence[Mapping[str, float]], margin: float) -> float:
    """Move ``start_s`` back to the first word ending after it, within the margin."""
    candidate = next(
        (word for word in words if float(word["end_s"]) > float(start_s)),
        None,
    )
    if candidate is None:
        return round(float(start_s), TIME_DECIMALS)
    word_start = float(candidate["start_s"])
    if float(start_s) > word_start - margin:
        return round(max(0.0, word_start - margin), TIME_DECIMALS)
    return round(float(start_s), TIME_DECIMALS)


def _snap_end(end_s: float, words: Sequence[Mapping[str, float]], margin: float) -> float:
    """Move ``end_s`` forward to the last word starting before it, within the margin."""
    candidate: Mapping[str, float] | None = None
    for word in words:
        if float(word["start_s"]) < float(end_s):
            candidate = word
    if candidate is None:
        return round(float(end_s), TIME_DECIMALS)
    word_end = float(candidate["end_s"])
    if float(end_s) < word_end + margin:
        return round(word_end + margin, TIME_DECIMALS)
    return round(float(end_s), TIME_DECIMALS)
