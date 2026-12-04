"""Pure voicecorpus helpers: transcript loading, segment selection, audio render.

Stdlib plus numpy only, so the tests can import this module without SpeechBrain
or torch. The runner drives the heavy parts (model load, embedding, verify
similarity) and calls into these helpers for the deterministic rules.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy

#: A segment shorter than this is too small to embed reliably.
MIN_EMBED_S = 1.0
#: Consecutive kept segments join when the gap between them is at most this.
JOIN_GAP_S = 0.6
#: Reference clip length bounds, in seconds.
REFERENCE_MIN_S = 7.0
REFERENCE_MAX_S = 30.0
#: Embedding audio is resampled to this rate, mono.
EMBED_RATE_HZ = 16000
#: Output clips are rendered to this rate, mono 16-bit PCM WAV.
OUT_RATE_HZ = 24000
#: Fade at both clip ends, in milliseconds.
FADE_MS = 10.0
#: Peak-normalise clips to this level, in dBFS.
TARGET_PEAK_DBFS = -3.0
#: A corpus under this total succeeds with a warning.
SMALL_CORPUS_S = 60.0


class CorpusError(ValueError):
    """A domain error the runner reports as a failed run."""


@dataclass(frozen=True)
class Segment:
    """One timed transcript segment."""

    start_s: float
    end_s: float
    text: str

    @property
    def duration_s(self) -> float:
        return max(0.0, self.end_s - self.start_s)


@dataclass(frozen=True)
class Run:
    """A contiguous run of kept segments."""

    segments: tuple[Segment, ...]
    similarities: tuple[float, ...]

    @property
    def start_s(self) -> float:
        return self.segments[0].start_s

    @property
    def end_s(self) -> float:
        return self.segments[-1].end_s

    @property
    def duration_s(self) -> float:
        return max(0.0, self.end_s - self.start_s)

    @property
    def text(self) -> str:
        return " ".join(seg.text.strip() for seg in self.segments if seg.text.strip()).strip()

    @property
    def similarity(self) -> float:
        if not self.similarities:
            return 0.0
        return float(sum(self.similarities) / len(self.similarities))


def load_segments(path: Path) -> list[Segment]:
    """Load timed segments from a whisper JSON sidecar."""
    data = json.loads(path.read_text(encoding="utf-8"))
    raw = data.get("segments")
    if not isinstance(raw, list):
        raise CorpusError(f"{path.name}: transcript has no segments list")
    segments: list[Segment] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise CorpusError(f"{path.name}: segment {index} is not an object")
        start = _float_field(item, "start_s", path.name, index)
        end = _float_field(item, "end_s", path.name, index)
        if end < start:
            raise CorpusError(f"{path.name}: segment {index} ends before it starts")
        text = str(item.get("text") or "").strip()
        segments.append(Segment(start_s=start, end_s=end, text=text))
    segments.sort(key=lambda seg: (seg.start_s, seg.end_s))
    return segments


def _float_field(item: Mapping[str, Any], key: str, name: str, index: int) -> float:
    value = item.get(key)
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise CorpusError(f"{name}: segment {index} has no finite {key}")
    return float(value)


def validate_bounds(min_seconds: float, max_seconds: float) -> None:
    """Reject an inverted duration window."""
    if min_seconds > max_seconds:
        raise CorpusError(f"min-seconds ({min_seconds:g}) is above max-seconds ({max_seconds:g})")


def validate_reference_duration(duration_s: float) -> None:
    """The reference clip must be clean and within the supported window."""
    if duration_s < REFERENCE_MIN_S or duration_s > REFERENCE_MAX_S:
        raise CorpusError(
            f"reference is {duration_s:.2f} s; it must be {REFERENCE_MIN_S:g} to "
            f"{REFERENCE_MAX_S:g} s of clean speech from the target speaker"
        )


def to_mono(samples: numpy.ndarray) -> numpy.ndarray:
    """Reduce any audio shape to mono float64."""
    data = numpy.asarray(samples, dtype=numpy.float64)
    if data.ndim == 0:
        return numpy.zeros(0, dtype=numpy.float64)
    if data.ndim == 1:
        return data
    # soundfile returns (frames, channels); tolerate (channels, frames) too.
    max_channels = 8
    if data.shape[0] <= max_channels and data.shape[0] < data.shape[-1]:
        data = numpy.moveaxis(data, 0, -1)
    return numpy.mean(data, axis=-1, dtype=numpy.float64)


def resample(samples: numpy.ndarray, src_rate: int, dst_rate: int) -> numpy.ndarray:
    """Linear resampling for embedding; good enough for speaker similarity."""
    data = to_mono(samples)
    if src_rate == dst_rate or data.size == 0:
        return data.astype(numpy.float64, copy=False)
    if src_rate <= 0 or dst_rate <= 0:
        raise CorpusError("audio sample rate must be positive")
    duration = data.size / float(src_rate)
    dst_count = max(1, int(round(duration * dst_rate)))
    src_x = numpy.linspace(0.0, duration, num=data.size, endpoint=False)
    dst_x = numpy.linspace(0.0, duration, num=dst_count, endpoint=False)
    return numpy.interp(dst_x, src_x, data).astype(numpy.float64)


def slice_audio(samples: numpy.ndarray, rate: int, start_s: float, end_s: float) -> numpy.ndarray:
    """Slice audio by seconds, clamped to the available range."""
    data = to_mono(samples)
    start = max(0, int(round(start_s * rate)))
    end = min(data.size, int(round(end_s * rate)))
    if end <= start:
        return numpy.zeros(0, dtype=numpy.float64)
    return data[start:end].copy()


def cosine_similarity(left: numpy.ndarray, right: numpy.ndarray) -> float:
    """Cosine similarity between two embedding vectors."""
    a = numpy.asarray(left, dtype=numpy.float64).reshape(-1)
    b = numpy.asarray(right, dtype=numpy.float64).reshape(-1)
    if a.size == 0 or b.size == 0:
        return 0.0
    denom = float(numpy.linalg.norm(a) * numpy.linalg.norm(b))
    if denom <= 0.0 or not math.isfinite(denom):
        return 0.0
    value = float(numpy.dot(a, b) / denom)
    if not math.isfinite(value):
        return 0.0
    return max(-1.0, min(1.0, value))


def select_and_group(
    segments: Sequence[Segment],
    similarities: Sequence[float],
    threshold: float,
    min_seconds: float,
    max_seconds: float,
) -> list[Run]:
    """Keep similar segments, join close ones, split long runs, drop short runs."""
    if len(segments) != len(similarities):
        raise CorpusError("segments and similarities must have the same length")
    kept: list[tuple[Segment, float]] = []
    for segment, similarity in zip(segments, similarities, strict=True):
        if segment.duration_s < MIN_EMBED_S:
            continue
        if float(similarity) >= threshold:
            kept.append((segment, float(similarity)))
    joined = _join_runs(kept)
    split = _split_runs(joined, max_seconds)
    return [run for run in split if run.duration_s >= min_seconds - 1e-6]


def _join_runs(kept: Sequence[tuple[Segment, float]]) -> list[Run]:
    runs: list[Run] = []
    current_segments: list[Segment] = []
    current_sims: list[float] = []
    for segment, similarity in kept:
        if not current_segments:
            current_segments = [segment]
            current_sims = [similarity]
            continue
        gap = segment.start_s - current_segments[-1].end_s
        if gap <= JOIN_GAP_S + 1e-6:
            current_segments.append(segment)
            current_sims.append(similarity)
        else:
            runs.append(Run(tuple(current_segments), tuple(current_sims)))
            current_segments = [segment]
            current_sims = [similarity]
    if current_segments:
        runs.append(Run(tuple(current_segments), tuple(current_sims)))
    return runs


def _split_runs(runs: Sequence[Run], max_seconds: float) -> list[Run]:
    out: list[Run] = []
    for run in runs:
        out.extend(_split_run(run, max_seconds))
    return out


def _split_run(run: Run, max_seconds: float) -> list[Run]:
    if run.duration_s <= max_seconds + 1e-6:
        return [run]
    parts: list[Run] = []
    start = 0
    segs = list(run.segments)
    sims = list(run.similarities)
    while start < len(segs):
        end = _split_end(segs, start, max_seconds)
        parts.append(Run(tuple(segs[start:end]), tuple(sims[start:end])))
        start = end
    return parts


def _split_end(segs: Sequence[Segment], start: int, max_seconds: float) -> int:
    origin = segs[start].start_s
    end = start + 1
    for index in range(start + 1, len(segs)):
        candidate_end = segs[index].end_s
        if candidate_end - origin <= max_seconds + 1e-6:
            end = index + 1
        else:
            break
    return end


def render_clip(samples: numpy.ndarray, rate: int) -> numpy.ndarray:
    """Render an output clip: 24 kHz mono, 10 ms fades, peak-normalised to -3 dBFS."""
    data = resample(samples, rate, OUT_RATE_HZ)
    data = _apply_fades(data, OUT_RATE_HZ)
    data = _peak_normalise(data, TARGET_PEAK_DBFS)
    return numpy.clip(data, -1.0, 1.0).astype(numpy.float64)


def _apply_fades(samples: numpy.ndarray, rate: int) -> numpy.ndarray:
    data = numpy.asarray(samples, dtype=numpy.float64).copy()
    fade = int(round(rate * FADE_MS / 1000.0))
    fade = min(fade, data.size // 2)
    if fade <= 0:
        return data
    ramp = numpy.linspace(0.0, 1.0, num=fade, endpoint=True, dtype=numpy.float64)
    data[:fade] *= ramp
    data[-fade:] *= ramp[::-1]
    return data


def _peak_normalise(samples: numpy.ndarray, target_dbfs: float) -> numpy.ndarray:
    data = numpy.asarray(samples, dtype=numpy.float64)
    peak = float(numpy.max(numpy.abs(data))) if data.size else 0.0
    if peak <= 0.0:
        return data.copy()
    target = 10.0 ** (target_dbfs / 20.0)
    return data * (target / peak)


def to_pcm16(samples: numpy.ndarray) -> numpy.ndarray:
    """Convert float audio in [-1, 1] to int16 PCM."""
    clipped = numpy.clip(numpy.asarray(samples, dtype=numpy.float64), -1.0, 1.0)
    return numpy.rint(clipped * 32767.0).astype(numpy.int16)


def wav_peak_dbfs(samples: numpy.ndarray) -> float:
    """Peak level in dBFS for float audio."""
    peak = float(numpy.max(numpy.abs(numpy.asarray(samples, dtype=numpy.float64))))
    if peak <= 0.0:
        return -math.inf
    return 20.0 * math.log10(peak)


def build_corpus_json(
    clips: Sequence[Mapping[str, Any]],
    threshold: float,
    min_seconds: float,
    max_seconds: float,
    segments_kept: int,
    segments_dropped: int,
) -> dict[str, Any]:
    """The corpus manifest written beside the clips."""
    total_s = float(sum(float(clip["seconds"]) for clip in clips))
    warnings: list[str] = []
    if 0 < total_s < SMALL_CORPUS_S:
        warnings.append(
            f"corpus is {total_s:.1f} s total, which is little for a voice profile; "
            "aim for at least 60 s of clean clips"
        )
    return {
        "threshold": float(threshold),
        "min_seconds": float(min_seconds),
        "max_seconds": float(max_seconds),
        "segments_kept": int(segments_kept),
        "segments_dropped": int(segments_dropped),
        "total_clips": len(clips),
        "total_seconds": round(total_s, 3),
        "warnings": warnings,
        "clips": list(clips),
    }
