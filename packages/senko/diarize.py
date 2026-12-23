"""Offline speaker diarization core: energy VAD, spectral-centroid split, overlap flag.

The method is a dependency-light heuristic (numpy only), not a neural speaker
model, so it needs no weights and no downloads:

- A frame is voiced when its RMS reaches ``VAD_RMS``; quieter frames are silent.
- A voiced frame whose spectrum shows two strong peaks is *mixed* (overlapping
  speakers). Mixed speech is never split: it is one segment with
  ``overlap = True`` and the speaker label ``MIXED``.
- Any other voiced frame is labelled by its spectral centroid: the first speaker
  seen keeps its centroid, a later frame within ``CENTROID_TOL`` of it joins that
  speaker, and anything else opens the next ``SPEAKER_NN`` in time order.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import numpy

FRAME_S: Final = 0.02
VAD_RMS: Final = 0.01
PEAK_RATIO: Final = 0.3
CENTROID_TOL: Final = 0.15
MIN_DUR_S: Final = 0.2
GAP_S: Final = 0.1
DC_CUT_HZ: Final = 50.0
SILENT: Final = -1
MIXED: Final = -2
MIXED_LABEL: Final = "MIXED"
MIXED_PEAKS: Final = 2
MIN_BINS: Final = 3


@dataclass(frozen=True)
class Segment:
    """One diarized span; ``overlap`` marks mixed speech kept as a single span."""

    start_s: float
    end_s: float
    speaker: str
    overlap: bool

    def as_row(self) -> dict[str, object]:
        """Serialise to the JSON segment shape (times rounded to milliseconds)."""
        return {
            "start_s": round(self.start_s, 3),
            "end_s": round(self.end_s, 3),
            "speaker": self.speaker,
            "overlap": self.overlap,
        }


def frame_size(rate: int) -> int:
    """Samples per analysis frame (``FRAME_S`` seconds, at least one sample)."""
    return max(1, round(FRAME_S * rate))


def frame_energy(mono: numpy.ndarray, rate: int) -> numpy.ndarray:
    """Root-mean-square level of each whole analysis frame."""
    size = frame_size(rate)
    count = len(mono) // size
    if count == 0:
        return numpy.zeros(0, dtype=numpy.float64)
    blocks = numpy.reshape(mono[: count * size], (count, size))
    return numpy.sqrt(numpy.mean(blocks**2, axis=1))


def _spectrum(block: numpy.ndarray, rate: int) -> tuple[numpy.ndarray, numpy.ndarray]:
    """Hann-windowed magnitude spectrum with the DC region cut off."""
    window = numpy.hanning(len(block))
    freqs = numpy.fft.rfftfreq(len(block), 1.0 / rate)
    mag = numpy.abs(numpy.fft.rfft(block * window))
    keep = freqs >= DC_CUT_HZ
    return freqs[keep], mag[keep]


def _is_mixed(mag: numpy.ndarray) -> bool:
    """True when ``MIXED_PEAKS`` local maxima reach ``PEAK_RATIO`` of the strongest bin."""
    if len(mag) < MIN_BINS or float(mag.max()) <= 0.0:
        return False
    floor = PEAK_RATIO * float(mag.max())
    middle = mag[1:-1]
    is_peak = (middle >= floor) & (middle > mag[:-2]) & (middle >= mag[2:])
    return int(numpy.count_nonzero(is_peak)) >= MIXED_PEAKS


def _centroid(freqs: numpy.ndarray, mag: numpy.ndarray) -> float:
    """Spectral centroid in Hz (0.0 for an all-zero spectrum)."""
    total = float(mag.sum())
    return float(numpy.sum(freqs * mag) / total) if total > 0.0 else 0.0


def _assign(centroid: float, centroids: list[float]) -> int:
    """Index of the first speaker within ``CENTROID_TOL``; otherwise a new speaker."""
    for index, reference in enumerate(centroids):
        if reference > 0.0 and abs(centroid - reference) / reference <= CENTROID_TOL:
            return index
    centroids.append(centroid)
    return len(centroids) - 1


def label_frames(mono: numpy.ndarray, rate: int) -> list[int]:
    """Per-frame label: a speaker index, ``MIXED``, or ``SILENT``."""
    size = frame_size(rate)
    centroids: list[float] = []
    labels: list[int] = []
    for index, level in enumerate(frame_energy(mono, rate)):
        if level < VAD_RMS:
            labels.append(SILENT)
            continue
        freqs, mag = _spectrum(mono[index * size : (index + 1) * size], rate)
        if _is_mixed(mag):
            labels.append(MIXED)
        else:
            labels.append(_assign(_centroid(freqs, mag), centroids))
    return labels


def _runs(labels: Sequence[int]) -> list[tuple[int, int, int]]:
    """Contiguous runs of one non-silent label as ``(label, first, end)`` frames."""
    runs: list[tuple[int, int, int]] = []
    for index, label in enumerate(labels):
        if label == SILENT:
            continue
        if runs and runs[-1][0] == label and runs[-1][2] == index:
            runs[-1] = (label, runs[-1][1], index + 1)
        else:
            runs.append((label, index, index + 1))
    return runs


def _bridge(runs: list[tuple[int, int, int]], gap_frames: int) -> list[tuple[int, int, int]]:
    """Join same-label runs separated by a silent gap of at most ``gap_frames``."""
    bridged: list[tuple[int, int, int]] = []
    for label, first, end in runs:
        if bridged and bridged[-1][0] == label and first - bridged[-1][2] <= gap_frames:
            bridged[-1] = (label, bridged[-1][1], end)
        else:
            bridged.append((label, first, end))
    return bridged


def _speaker_name(label: int) -> str:
    return MIXED_LABEL if label == MIXED else f"SPEAKER_{label:02d}"


def merge_segments(labels: Sequence[int], frame_s: float = FRAME_S) -> list[Segment]:
    """Turn frame labels into segments: gaps bridged, short spans dropped, mixed kept whole."""
    gap_frames = round(GAP_S / frame_s)
    min_frames = round(MIN_DUR_S / frame_s)
    segments: list[Segment] = []
    for label, first, end in _bridge(_runs(labels), gap_frames):
        if end - first < min_frames:
            continue
        segments.append(
            Segment(
                start_s=first * frame_s,
                end_s=end * frame_s,
                speaker=_speaker_name(label),
                overlap=label == MIXED,
            )
        )
    return segments


def diarize(mono: numpy.ndarray, rate: int) -> list[Segment]:
    """Diarize a mono signal into speaker segments (mixed speech as one flagged span)."""
    return merge_segments(label_frames(mono, rate), frame_size(rate) / rate)
