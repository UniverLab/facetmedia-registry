"""Highlights from a whisper transcript: scored segments become cited clips.

``video-ops.highlights`` cuts a long recording into ``count`` clips: every
transcript segment is scored by word density, the top-N non-overlapping
segments win, and each window is clamped or expanded to
``[min_s, max_s]`` around its center, re-snapped outward to word boundaries
with ``snapwords`` (zero margin, so a cited cut never invents a range the
transcript does not carry), and never leaves the transcript's first word
start to last word end. The runner renders one ``transcode_args`` clip per
pick and writes a ``<name>.highlights.json`` sidecar with the cited
title, start, end, and score of each clip.

Stdlib only, like ``cutpoints.py``: the runner wires these helpers to the
bundled FFmpeg binary, and ``tests/test_video_ops_highlights.py`` pins the
exact picks on ``examples/highlights.words.json``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from facet_lib import snapwords

#: Snapping margin: zero, so a cited cut lands exactly on word boundaries.
SNAP_MARGIN_S: float = 0.0
#: Words kept in a clip title.
TITLE_WORDS: int = 7
#: Default picks and duration bounds, mirrored in ``package.toml``.
DEFAULT_COUNT: int = 3
DEFAULT_MIN_S: float = 15.0
DEFAULT_MAX_S: float = 60.0


def clip_title(text: str) -> str:
    """The clip title: the first seven words of a segment's text."""
    return " ".join(text.split()[:TITLE_WORDS])


def score_segments(segments: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Score each segment by word density, densest first, ties by start.

    The score is ``round(words / duration_s, 3)``; a segment with no timed
    words or no duration scores ``0.0`` instead of dividing by zero.
    """
    scored: list[dict[str, Any]] = []
    for segment in segments:
        items = segment.get("words")
        count = len(items) if isinstance(items, list) else 0
        start_s = float(segment["start_s"])
        end_s = float(segment["end_s"])
        duration_s = end_s - start_s
        score = round(count / duration_s, 3) if duration_s > 0 else 0.0
        scored.append(
            {
                "start_s": start_s,
                "end_s": end_s,
                "text": str(segment.get("text", "")),
                "score": score,
            }
        )
    scored.sort(key=lambda item: (-item["score"], item["start_s"]))
    return scored


def load_transcript(path: Path | str) -> tuple[list[dict[str, float]], list[dict[str, Any]]]:
    """The flat timed words and the scored segments of a whisper sidecar.

    Refuses a missing file as ``no transcript`` and anything that is not a
    whisper sidecar as ``bad transcript``; every refusal carries the
    ``highlights:`` prefix so a run without a transcription fails loudly.
    """
    sidecar = Path(path)
    if not sidecar.is_file():
        raise ValueError(f"highlights: no transcript: {sidecar} is missing")
    try:
        words = snapwords.load_words(sidecar)
    except ValueError as exc:
        raise ValueError(f"highlights: bad transcript: {exc}") from None
    try:
        data = json.loads(sidecar.read_text(encoding="utf-8"))
        segments = [_segment(segment) for segment in data["segments"]]
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"highlights: bad transcript: {exc}") from None
    return words, segments


def _segment(segment: Any) -> dict[str, Any]:
    """One sidecar segment as ``start_s``, ``end_s``, ``text`` and timed words."""
    if not isinstance(segment, Mapping):
        raise TypeError("not a whisper sidecar: a segment is not an object")
    items = segment.get("words")
    timed: list[dict[str, float]] = []
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, Mapping):
                continue
            start_s = item.get("start_s")
            end_s = item.get("end_s")
            if _is_time(start_s) and _is_time(end_s):
                timed.append(
                    {
                        "start_s": round(float(start_s), 3),
                        "end_s": round(float(end_s), 3),
                    }
                )
    return {
        "start_s": float(segment["start_s"]),
        "end_s": float(segment["end_s"]),
        "text": str(segment.get("text", "")),
        "words": timed,
    }


def _is_time(value: Any) -> bool:
    """Whether ``value`` is a finite number a timestamp can be built from."""
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and float(value) == float(value)
        and abs(float(value)) != float("inf")
    )


def pick_clips(
    words: Sequence[Mapping[str, float]],
    segments: Sequence[Mapping[str, Any]],
    count: int = DEFAULT_COUNT,
    min_s: float = DEFAULT_MIN_S,
    max_s: float = DEFAULT_MAX_S,
) -> list[dict[str, Any]]:
    """The top-``count`` non-overlapping clips, chronological, cited to words.

    Each winning segment is clamped or expanded to ``[min_s, max_s]`` around
    its center, shifted inside the transcript range, re-snapped outward to
    word boundaries, and capped back to ``max_s`` on a word end when the
    snap overshoots, so every clip respects both bounds and never leaves
    the transcript's first word start to last word end.
    """
    if count < 1:
        raise ValueError(f"highlights: count must be at least 1 (got {count})")
    if min_s > max_s:
        raise ValueError(f"highlights: min-duration-s {min_s:g} exceeds max-duration-s {max_s:g}")
    if not words:
        raise ValueError("highlights: no word timings in transcript")
    first_s = min(float(word["start_s"]) for word in words)
    last_s = max(float(word["end_s"]) for word in words)
    chosen: list[dict[str, Any]] = []
    for candidate in score_segments(segments):
        if len(chosen) >= count:
            break
        clip = _fit_clip(candidate, words, first_s, last_s, min_s, max_s)
        if all(
            clip["end_s"] <= kept["start_s"] or clip["start_s"] >= kept["end_s"] for kept in chosen
        ):
            chosen.append(clip)
    chosen.sort(key=lambda clip: clip["start_s"])
    return chosen


def prepare(
    params: Mapping[str, Any], name: str, video: str, sidecar: Path | str
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Validated render records and the sidecar document, without FFmpeg.

    The runner renders one clip per record and writes the document as
    ``<name>.highlights.json``; every refusal carries the ``highlights:``
    prefix from ``load_transcript`` or ``pick_clips``.
    """
    words, segments = load_transcript(sidecar)
    count = int(params.get("count", DEFAULT_COUNT))
    min_s = float(params.get("min-duration-s", DEFAULT_MIN_S))
    max_s = float(params.get("max-duration-s", DEFAULT_MAX_S))
    crf = int(params.get("crf", 23))
    clips = pick_clips(words, segments, count, min_s, max_s)
    records: list[dict[str, Any]] = []
    index: list[dict[str, Any]] = []
    for position, clip in enumerate(clips, start=1):
        out_file = f"{name}-h{position}.mp4"
        records.append(
            {
                "file": out_file,
                "asset": f"{name}-h{position}",
                "title": clip["title"],
                "start_s": clip["start_s"],
                "end_s": clip["end_s"],
                "resolved": {
                    "video": video,
                    "transcript": str(sidecar),
                    "name": name,
                    "count": count,
                    "min-duration-s": min_s,
                    "max-duration-s": max_s,
                    "crf": crf,
                    "start-s": clip["start_s"],
                    "end-s": clip["end_s"],
                },
            }
        )
        index.append({**clip, "file": out_file})
    doc = {"count": count, "transcript": str(sidecar), "clips": index}
    return records, doc


def _fit_clip(
    candidate: Mapping[str, Any],
    words: Sequence[Mapping[str, float]],
    first_s: float,
    last_s: float,
    min_s: float,
    max_s: float,
) -> dict[str, Any]:
    """One winning segment clamped to ``[min_s, max_s]`` and snapped to words."""
    start_s = float(candidate["start_s"])
    end_s = float(candidate["end_s"])
    duration_s = end_s - start_s
    if duration_s < min_s:
        pad_s = (min_s - duration_s) / 2.0
        start_s, end_s = _shift_into(start_s - pad_s, end_s + pad_s, first_s, last_s)
    elif duration_s > max_s:
        center_s = (start_s + end_s) / 2.0
        start_s, end_s = _shift_into(
            center_s - max_s / 2.0, center_s + max_s / 2.0, first_s, last_s
        )
    snapped = snapwords.snap_times(start_s, end_s, words, SNAP_MARGIN_S)
    start_s, end_s = float(snapped[0]), float(snapped[1])
    if end_s - start_s > max_s:
        end_s = _word_end_before(words, start_s, start_s + max_s, last_s)
    return {
        "title": clip_title(str(candidate.get("text", ""))),
        "start_s": round(start_s, 3),
        "end_s": round(end_s, 3),
        "score": candidate["score"],
    }


def _shift_into(start_s: float, end_s: float, first_s: float, last_s: float) -> tuple[float, float]:
    """Shift a window inside ``[first_s, last_s]`` keeping its duration."""
    if end_s - start_s >= last_s - first_s:
        return first_s, last_s
    if start_s < first_s:
        end_s += first_s - start_s
        start_s = first_s
    if end_s > last_s:
        start_s -= end_s - last_s
        end_s = last_s
    start_s = max(start_s, first_s)
    return start_s, end_s


def _word_end_before(
    words: Sequence[Mapping[str, float]], start_s: float, limit_s: float, last_s: float
) -> float:
    """The last word end within ``[start_s, limit_s]``, else the limit itself."""
    best: float | None = None
    for word in words:
        word_s = float(word["start_s"])
        word_e = float(word["end_s"])
        if word_s >= start_s and word_e <= limit_s:
            best = word_e
    if best is not None and best > start_s:
        return round(best, 3)
    return round(min(limit_s, last_s), 3)
