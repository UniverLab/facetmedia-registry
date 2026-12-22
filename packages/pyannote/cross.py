"""Word-level speaker attribution: cross diarization segments with STT timestamps.

Stdlib only: the runner imports this module next to itself, and the tests
import it with no package environment at all.

A ``whisper.transcribe`` or ``cohere-transcribe.transcribe`` JSON sidecar
keeps every timed word under ``segments[*].words[*]`` with ``start_s`` and
``end_s``. :func:`attribute_words` gives each word the speaker whose segment
overlaps it most (a word in a silence gap falls back to the nearest
segment), then groups consecutive same-speaker words into utterances.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

DECIMALS: Final = 3
MIN_ATTRIBUTION: Final = 1.0

try:
    from facet_lib import snapwords as _snapwords
except ImportError:
    try:
        import snapwords as _snapwords  # type: ignore[no-redef]
    except ImportError:
        _snapwords = None  # type: ignore[assignment]


@dataclass(frozen=True)
class Segment:
    """One diarized span; ``overlap`` marks mixed speech kept as a single span."""

    start_s: float
    end_s: float
    speaker: str
    overlap: bool = False

    def as_row(self) -> dict[str, object]:
        """Serialise to the JSON segment shape (times rounded to milliseconds)."""
        return {
            "start_s": round(self.start_s, DECIMALS),
            "end_s": round(self.end_s, DECIMALS),
            "speaker": self.speaker,
            "overlap": self.overlap,
        }


def _is_time(value: Any) -> bool:
    """Whether ``value`` is a finite number a timestamp can be built from."""
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _span(raw: Mapping[str, Any]) -> tuple[float, float, str] | None:
    """One raw diarization turn as ``(start, end, speaker)``, or None."""
    start = raw.get("start_s", raw.get("start"))
    end = raw.get("end_s", raw.get("end"))
    speaker = raw.get("speaker")
    if not _is_time(start) or not _is_time(end):
        return None
    if not isinstance(speaker, str) or not speaker:
        return None
    if float(end) <= float(start):
        return None
    return float(start), float(end), speaker


def normalize_segments(raw: Sequence[Mapping[str, Any]], exclusive: bool) -> list[Segment]:
    """Sorted millisecond segments; exclusive mode clips overlaps away.

    Overlaps in standard mode are kept as the model reported them. In
    exclusive mode every instant belongs to exactly one speaker, so an
    earlier segment ends where the next one starts.
    """
    spans = [span for item in raw if isinstance(item, Mapping) for span in [_span(item)] if span]
    spans.sort(key=lambda span: (span[0], span[1]))
    if exclusive:
        spans = _clip_overlaps(spans)
    return [
        Segment(start_s=round(start, DECIMALS), end_s=round(end, DECIMALS), speaker=speaker)
        for start, end, speaker in spans
        if round(end, DECIMALS) > round(start, DECIMALS)
    ]


def _clip_overlaps(spans: list[tuple[float, float, str]]) -> list[tuple[float, float, str]]:
    """Truncate each span at the next span's start so none overlap."""
    clipped: list[tuple[float, float, str]] = []
    for index, (start, stop, speaker) in enumerate(spans):
        limit = spans[index + 1][0] if index + 1 < len(spans) else stop
        clipped_end = min(stop, limit)
        if clipped_end > start:
            clipped.append((start, clipped_end, speaker))
    return clipped


def _snapwords_module() -> Any | None:
    """The shared ``snapwords`` helper when the environment provides it.

    This module stays stdlib-only so the tests import it with no package
    environment at all; the runner's environment copies ``lib/snapwords.py``
    in as ``facet_lib.snapwords`` (see ``uses`` in ``package.toml``).
    """
    return _snapwords


def load_transcript_words(path: Path) -> list[dict[str, Any]]:
    """Every timed word of a Whisper or Cohere sidecar, sorted by start.

    The file must be a JSON sidecar with ``segments[*].words[*]`` carrying
    ``start_s``, ``end_s`` and ``word``; a ``probability`` survives when the
    model wrote one (Whisper) and is absent otherwise (Cohere). The sidecar
    shape and its timestamps are validated with ``snapwords.load_words``
    whenever that helper is importable; the ``word`` text and the optional
    ``probability`` are read here because ``snapwords`` keeps timestamps only.
    """
    try:
        data: Any = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path}: not a transcript sidecar ({exc})") from None
    if not isinstance(data, Mapping) or not isinstance(data.get("segments"), list):
        raise ValueError(f"{path}: not a transcript sidecar")
    helper = _snapwords_module()
    if helper is not None:
        try:
            helper.load_words(path)
        except (OSError, ValueError) as exc:
            raise ValueError(f"{path}: not a transcript sidecar ({exc})") from None
    words = _timed_words(data["segments"])
    if not words:
        raise ValueError(f"{path}: no word timings")
    words.sort(key=lambda word: (float(word["start_s"]), float(word["end_s"])))
    return words


def _timed_words(segments: Sequence[Any]) -> list[dict[str, Any]]:
    """Words carrying ``start_s``, ``end_s`` and ``word``, with ``probability`` kept."""
    words: list[dict[str, Any]] = []
    for segment in segments:
        if not isinstance(segment, Mapping):
            raise ValueError("not a transcript sidecar: a segment is not an object")
        items = segment.get("words")
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, Mapping):
                continue
            word = _timed_word(item)
            if word is not None:
                words.append(word)
    return words


def _timed_word(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """One timed word, or None when it carries no usable timestamps or text."""
    start_s = item.get("start_s")
    end_s = item.get("end_s")
    text = item.get("word", item.get("text"))
    if not _is_time(start_s) or not _is_time(end_s) or not isinstance(text, str):
        return None
    if not text.strip() or float(end_s) <= float(start_s):
        return None
    word: dict[str, Any] = {
        "start_s": round(float(start_s), DECIMALS),
        "end_s": round(float(end_s), DECIMALS),
        "word": text.strip(),
    }
    probability = item.get("probability")
    if _is_time(probability):
        word["probability"] = round(float(probability), DECIMALS)
    return word


def _overlap(word: Mapping[str, Any], segment: Segment) -> float:
    """Seconds the word and the segment share."""
    return max(
        0.0, min(float(word["end_s"]), segment.end_s) - max(float(word["start_s"]), segment.start_s)
    )


def _nearest(segments: Sequence[Segment], when: float) -> Segment:
    """The segment whose span lies closest to the instant ``when``."""
    return min(
        segments,
        key=lambda seg: (
            0.0
            if seg.start_s <= when <= seg.end_s
            else min(abs(when - seg.start_s), abs(when - seg.end_s))
        ),
    )


def _speaker_of(word: Mapping[str, Any], segments: Sequence[Segment]) -> str:
    """The speaker owning a word: most overlap wins, gaps fall back nearest."""
    scored = [(seg, _overlap(word, seg)) for seg in segments]
    best = max(scored, key=lambda scored_seg: scored_seg[1])
    if best[1] > 0.0:
        return best[0].speaker
    return _nearest(segments, (float(word["start_s"]) + float(word["end_s"])) / 2.0).speaker


def attribute_words(
    segments: Sequence[Segment], words: Sequence[Mapping[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Words with their speaker plus same-speaker utterances grouping them.

    Raises when there is nothing to cross: no segments or no words.
    """
    if not segments:
        raise ValueError("attribute_words needs at least one segment")
    if not words:
        raise ValueError("attribute_words needs at least one word")
    attributed = [
        {
            **{key: word[key] for key in ("word", "start_s", "end_s") if key in word},
            "speaker": _speaker_of(word, segments),
        }
        for word in words
    ]
    for word, source in zip(attributed, words, strict=True):
        if "probability" in source:
            word["probability"] = source["probability"]
    return attributed, _utterances(attributed)


def _utterances(words: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Consecutive same-speaker words grouped into utterance rows."""
    utterances: list[dict[str, Any]] = []
    for word in words:
        if utterances and utterances[-1]["speaker"] == word["speaker"]:
            utterances[-1]["words"].append(word["word"])
            utterances[-1]["end_s"] = word["end_s"]
        else:
            utterances.append(
                {
                    "speaker": word["speaker"],
                    "start_s": word["start_s"],
                    "end_s": word["end_s"],
                    "words": [word["word"]],
                }
            )
    return utterances


def to_rttm(name: str, segments: Sequence[Segment]) -> str:
    """RTTM ``SPEAKER`` lines for the segments, one per line."""
    lines = [
        f"SPEAKER {name} 1 {seg.start_s:.3f} {seg.end_s - seg.start_s:.3f} "
        f"<NA> <NA> {seg.speaker} <NA> <NA>"
        for seg in segments
    ]
    return "\n".join(lines) + ("\n" if lines else "")


def verify_document(
    doc: Mapping[str, Any],
    exclusive: bool,
    has_transcript: bool,
    expected_words: Sequence[Mapping[str, Any]] | None = None,
) -> list[str]:
    """Problems with a pyannote JSON document under its mode, empty when it passes."""
    problems = _segment_problems(doc, exclusive=exclusive) + _license_problems(doc)
    if exclusive:
        problems += _exclusive_problems(doc, has_transcript, expected_words)
    else:
        if has_transcript:
            problems.append("transcript is refused in standard mode; use exclusive mode")
        if _carries_words(doc):
            problems.append("transcript words are refused in standard mode; use exclusive mode")
    return problems


def _segment_problems(doc: Mapping[str, Any], *, exclusive: bool = False) -> list[str]:
    """At least one segment, SPEAKER_NN labels in first-seen order, sane bounds."""
    rows = doc.get("segments")
    if not isinstance(rows, list) or not rows:
        return ["no segments"]
    problems: list[str] = []
    order: list[str] = []
    prev_end: float | None = None
    for row in rows:
        if not isinstance(row, Mapping):
            return ["a segment is not an object"]
        speaker = row.get("speaker")
        if not isinstance(speaker, str) or not speaker:
            problems.append("a segment has no speaker")
            continue
        if speaker not in order:
            order.append(speaker)
        start_s, end_s = row.get("start_s"), row.get("end_s")
        if not _is_time(start_s) or not _is_time(end_s) or float(end_s) <= float(start_s):
            problems.append(f"segment {speaker} has a bad span")
            continue
        if exclusive and prev_end is not None and float(start_s) < prev_end:
            problems.append(f"exclusive segments overlap at {start_s} < {prev_end}")
        prev_end = float(end_s)
    expected = [f"SPEAKER_{index:02d}" for index in range(len(order))]
    if order != expected:
        problems.append(f"speaker labels {order} are not in first-seen SPEAKER_NN order")
    return problems


def _license_problems(doc: Mapping[str, Any]) -> list[str]:
    """The asset/license record: MIT code plus the gated model note."""
    license_record = doc.get("license")
    if not isinstance(license_record, Mapping):
        return ["license record is missing"]
    expected = {
        "code": "MIT",
        "model": "pyannote/speaker-diarization-community-1",
        "model_spdx": "CC-BY-4.0",
        "gated": True,
    }
    return [
        f"license {key} is {license_record.get(key)!r}, expected {value!r}"
        for key, value in expected.items()
        if license_record.get(key) != value
    ]


def _carries_words(doc: Mapping[str, Any]) -> bool:
    """Whether the document carries attributed words or utterances."""
    return bool(doc.get("words")) or bool(doc.get("utterances"))


def _known_speakers(doc: Mapping[str, Any]) -> set[str]:
    """Speakers declared by valid segment rows in ``doc``."""
    rows = doc.get("segments")
    if not isinstance(rows, list):
        return set()
    return {
        row["speaker"]
        for row in rows
        if isinstance(row, Mapping) and isinstance(row.get("speaker"), str) and row["speaker"]
    }


def _word_entry_problem(word: Any, known_speakers: set[str]) -> str | None:
    """First contract problem in a single attributed word dict, or None."""
    if (
        not isinstance(word, Mapping)
        or not isinstance(word.get("speaker"), str)
        or not word["speaker"]
    ):
        return "missing speaker"
    text = word.get("word")
    start_s, end_s = word.get("start_s"), word.get("end_s")
    if not isinstance(text, str) or not text.strip():
        return "an attributed word has no text"
    if not _is_time(start_s) or not _is_time(end_s) or float(end_s) <= float(start_s):
        return f"word {text!r} has a bad span"
    if known_speakers and word["speaker"] not in known_speakers:
        return f"word {text!r} uses unknown speaker {word['speaker']!r}"
    return None


def _transcript_match_problems(
    words: Sequence[Mapping[str, Any]], expected_words: Sequence[Mapping[str, Any]] | None
) -> list[str]:
    """Compare attributed words against the optional transcript sidecar."""
    total = len(expected_words) if expected_words is not None else len(words)
    if total == 0:
        return ["transcript sidecar has no words"]
    share = len(words) / total
    if expected_words is not None and len(words) != len(expected_words):
        return [
            f"expected {len(expected_words)} attributed words, got {len(words)} "
            f"(word attribution {share:.3f})"
        ]
    if share < MIN_ATTRIBUTION:
        return [f"word attribution {share:.3f} is below {MIN_ATTRIBUTION:.3f}"]
    if expected_words is not None and [w["word"] for w in words] != [
        str(w["word"]) for w in expected_words
    ]:
        return ["attributed words do not match transcript sidecar"]
    return []


def _word_problems(
    words: Sequence[Any],
    known_speakers: set[str],
    expected_words: Sequence[Mapping[str, Any]] | None,
) -> list[str]:
    """Validate attributed word entries, speaker membership, and transcript match."""
    unattributed = sum(
        1
        for word in words
        if not isinstance(word, Mapping)
        or not isinstance(word.get("speaker"), str)
        or not word["speaker"]
    )
    if unattributed:
        return [f"{unattributed} words have no speaker"]
    for word in words:
        problem = _word_entry_problem(word, known_speakers)
        if problem is not None:
            return [problem]
    return _transcript_match_problems(words, expected_words)


def _exclusive_problems(
    doc: Mapping[str, Any],
    has_transcript: bool,
    expected_words: Sequence[Mapping[str, Any]] | None = None,
) -> list[str]:
    """Exclusive extras: a transcript, full attribution, matching utterances."""
    if not has_transcript:
        return ["exclusive mode needs a transcript sidecar"]
    words = doc.get("words")
    if not isinstance(words, list) or not words:
        return ["exclusive mode wrote no attributed words"]
    problems = _word_problems(words, _known_speakers(doc), expected_words)
    if problems:
        return problems
    utterances = doc.get("utterances")
    if not isinstance(utterances, list) or not utterances:
        return ["exclusive mode wrote no utterances"]
    if utterances != _utterances(words):
        return ["utterances do not match consecutive same-speaker words"]
    return []
