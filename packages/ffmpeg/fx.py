"""The ffmpeg.fx capability: a room reverb by convolution, whole clip or one window.

The impulse responses are generated here, never downloaded: a fixed-seed
exponentially decaying noise per room, at the clip's sample rate. Every clip
of the piece is decoded and validated before any output is written; then each
is convolved (``afir``), mixed with its dry signal, and lowered as a whole
when its sample peak would pass -1 dBFS. ``verify_fx`` re-measures the output.

The command builders live in ``graph`` (pure); the FFmpeg call is passed in,
so this module never imports the runner it is used by.
"""

from __future__ import annotations

import math
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import graph
import numpy
import soundfile
from facet_lib import audiopreview

FFmpegCall = Callable[[Sequence[str]], object]

FX_TAIL_S = graph.FX_TAIL_S
#: Reverberation time (s) and pre-delay (s) of each room.
FX_ROOMS: dict[str, tuple[float, float]] = {
    "small": (0.25, 0.005),
    "medium": (0.55, 0.015),
}
FX_IR_SEED = 19830101
FX_IR_ENERGY = 0.7
FX_WET_MIN = 0.05
FX_WET_MAX = 1.0
#: Four-tap echo marking a quote: delay in s, gain relative to the dry voice.
FX_ACCENT_ECHOES: tuple[tuple[float, float], ...] = (
    (0.045, 0.235),
    (0.080, 0.165),
    (0.125, 0.106),
    (0.190, 0.059),
)
#: The default wet per room: rooms sit under the voice, accent marks a quote at unity.
FX_ROOM_WET: dict[str, float] = {"small": 0.3, "medium": 0.3, "accent": 1.0}
#: A render whose peak passes the trigger is lowered to the render ceiling.
FX_RENDER_TRIGGER_DBFS = -1.002
FX_RENDER_CEILING_DBFS = -1.002
DURATION_TOL_S = 0.02
LUFS_TOL = 1.0
LUFS_MAX_GAIN = 3.0
PEAK_MAX_DBFS = -1.0
WINDOW_DIFF_MAX_DBFS = -50.0
#: A clip at or below either level carries no sound worth reverberating.
SILENT_PEAK_DBFS = -60.0
SILENT_LUFS = -70.0
#: The floor of every level reported in dB.
DB_FLOOR = -160.0


@dataclass(frozen=True)
class _Clip:
    """One validated clip: its decoded facts and its window, clamped to the clip."""

    name: str
    audio: Path
    rate: int
    duration_s: float
    lufs: float
    window: tuple[float, float] | None


def _accent_ir(rate: int) -> numpy.ndarray:
    """The accent room: four unit impulses at the echo delays, with the echo gains."""
    last = max(delay for delay, _ in FX_ACCENT_ECHOES)
    ir = numpy.zeros(int(round(last * rate)) + 1)
    for delay, gain in FX_ACCENT_ECHOES:
        ir[int(round(delay * rate))] = gain
    return ir


def generate_ir(room: str, rate: int) -> numpy.ndarray:
    """The room's impulse response: pre-delay silence, then decaying seeded noise.

    The noise decays 60 dB over the reverberation time and is scaled to unit
    energy times ``FX_IR_ENERGY``; the same room and rate always give the same samples.
    The accent room instead returns four unit impulses at the echo delays.
    """
    if room == "accent":
        return _accent_ir(rate)
    rt60, pre_s = FX_ROOMS[room]
    rng = numpy.random.default_rng(FX_IR_SEED)
    t = numpy.arange(int(round(rt60 * rate))) / rate
    decay = numpy.exp(-math.log(1000.0) * t / rt60)
    tail = rng.standard_normal(t.size) * decay
    ir = numpy.concatenate([numpy.zeros(int(round(pre_s * rate))), tail])
    return ir / numpy.linalg.norm(ir) * FX_IR_ENERGY


def room_and_wet(params: Mapping[str, Any]) -> tuple[str, float]:
    """The room and its wet: the room's default applies when wet is absent or None."""
    room = str(params.get("room", ""))
    if room not in FX_ROOM_WET:
        raise ValueError(f"room must be one of small, medium, accent (got {room!r})")
    raw = params.get("wet")
    wet = float(raw) if raw is not None else FX_ROOM_WET[room]
    if not FX_WET_MIN <= wet <= FX_WET_MAX:
        raise ValueError(f"wet must be from {FX_WET_MIN} to {FX_WET_MAX} (got {wet:g})")
    return room, wet


def _window_bounds(raw: Mapping[str, Any]) -> tuple[float, float] | None:
    """The requested window, or None for the whole clip; start-s and end-s go together."""
    name = str(raw["name"])
    start_raw, end_raw = raw.get("start-s"), raw.get("end-s")
    if (start_raw is None) != (end_raw is None):
        raise ValueError(f"{name}: start-s and end-s are given together or not at all")
    if start_raw is None or end_raw is None:
        return None
    start, end = float(start_raw), float(end_raw)
    if start < 0:
        raise ValueError(f"{name}: start-s must be 0 or more (got {start:g})")
    if end <= start:
        raise ValueError(f"{name}: end-s must be greater than start-s")
    return start, end


def _decode(path: Path, tmp: Path, tag: str, ffmpeg: FFmpegCall) -> tuple[numpy.ndarray, int]:
    tmp.mkdir(parents=True, exist_ok=True)
    decoded = tmp / f"{tag}.decoded.wav"
    ffmpeg(graph.measure_args(path, decoded))
    return audiopreview.read_wav(decoded)


def _load_clip(raw: Mapping[str, Any], tmp: Path, ffmpeg: FFmpegCall) -> _Clip:
    """Decode one clip and check its window against it; every refusal happens here."""
    name = str(raw["name"])
    audio = Path(str(raw["audio"]))
    window = _window_bounds(raw)
    samples, rate = _decode(audio, tmp, name, ffmpeg)
    duration = audiopreview.duration_s(samples, rate)
    lufs = audiopreview.integrated_lufs(samples, rate)
    if audiopreview.peak_dbfs(samples) <= SILENT_PEAK_DBFS or lufs <= SILENT_LUFS:
        raise ValueError(f"{name}: the clip is silent, nothing to reverberate")
    if window is not None:
        start, end = window
        if end > duration + DURATION_TOL_S:
            raise ValueError(f"{name}: end-s is past the clip's end ({duration:.2f} s)")
        if start >= duration:
            raise ValueError(f"{name}: start-s is past the clip's end ({duration:.2f} s)")
        window = (start, min(end, duration))
    return _Clip(name, audio, rate, duration, lufs, window)


def _render(
    clip: _Clip, room: str, wet: float, out_dir: Path, tmp: Path, ffmpeg: FFmpegCall
) -> Path:
    """One clip: convolve, mix, lower if the peak passes the trigger, write ``<name>.wav``."""
    tmp.mkdir(parents=True, exist_ok=True)
    ir = generate_ir(room, clip.rate)
    impulse = tmp / f"{clip.name}.ir.wav"
    soundfile.write(str(impulse), ir, clip.rate, subtype="FLOAT")
    graph_text = graph.fx_filtergraph(
        wet,
        ir.size / clip.rate,
        window=clip.window,
        sample_rate_hz=clip.rate,
    )
    raw = tmp / f"{clip.name}.raw.wav"
    ffmpeg(graph.fx_args(clip.audio, impulse, raw, graph_text))
    out = out_dir / f"{clip.name}.wav"
    samples, _ = audiopreview.read_wav(raw)
    peak = audiopreview.peak_dbfs(samples)
    # Every output is 16-bit PCM; only a peak past the trigger is also lowered.
    gain_db = FX_RENDER_CEILING_DBFS - peak if peak > FX_RENDER_TRIGGER_DBFS else None
    ffmpeg(graph.fx_finalize_args(raw, out, gain_db))
    return out


def render_clips(params: Mapping[str, Any], out_dir: Path, ffmpeg: FFmpegCall) -> list[Path]:
    """Validate every clip, then render each to ``<name>.wav`` in ``out_dir``."""
    room, wet = room_and_wet(params)
    raw_clips = [dict(clip) for clip in params.get("clip", [])]
    if not raw_clips:
        raise ValueError("ffmpeg.fx needs at least one clip")
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        clips = [
            _load_clip(raw, tmp / f"clip{index}", ffmpeg) for index, raw in enumerate(raw_clips)
        ]
        return [
            _render(clip, room, wet, out_dir, tmp / f"render{index}", ffmpeg)
            for index, clip in enumerate(clips)
        ]


def rms_dbfs(samples: numpy.ndarray) -> float:
    """Root-mean-square level in dBFS; an empty or silent signal reports the floor."""
    if samples.size == 0:
        return DB_FLOOR
    rms = float(numpy.sqrt(numpy.mean(numpy.square(samples))))
    return max(20.0 * math.log10(rms), DB_FLOOR) if rms > 0.0 else DB_FLOOR


def clip_params(params: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    for clip in params.get("clip", []):
        if str(clip["name"]) == name:
            return clip
    raise ValueError(f"no clip named {name!r} in the piece")


def _untouched_fit(rendered: numpy.ndarray, source: numpy.ndarray) -> tuple[float, float]:
    """The render's gain over the clip and the level of what is left after removing it.

    A render lowered to the peak ceiling scales the whole output, untouched part
    included, so the comparison fits that one gain first; reverb leaking into the
    part before the window is not a gain and stays audible.
    """
    denom = float(numpy.sum(numpy.square(source)))
    gain = float(numpy.sum(rendered * source)) / denom if denom > 0.0 else 1.0
    return 20.0 * math.log10(gain) if gain > 0.0 else DB_FLOOR, rms_dbfs(rendered - gain * source)


def _failures(checks: Sequence[tuple[bool, str]]) -> str | None:
    failed = [text for ok, text in checks if not ok]
    return "; ".join(failed) if failed else None


def verify_fx(
    params: Mapping[str, Any], path: Path, tmp: Path, ffmpeg: FFmpegCall
) -> dict[str, Any]:
    """Re-measure one output: duration, loudness, peak and, with a window, the untouched part."""
    clip = clip_params(params, path.stem)
    window = _window_bounds(clip)
    source, rate = _decode(Path(str(clip["audio"])), tmp / "src", "src", ffmpeg)
    rendered, _ = _decode(path, tmp / "out", "out", ffmpeg)
    src_duration = audiopreview.duration_s(source, rate)
    src_lufs = audiopreview.integrated_lufs(source, rate)
    out_duration = audiopreview.duration_s(rendered, rate)
    out_lufs = audiopreview.integrated_lufs(rendered, rate)
    out_peak = audiopreview.peak_dbfs(rendered)
    duration_error = abs(out_duration - (src_duration + FX_TAIL_S))
    diff_db: float | None = None
    fit_gain_db = 0.0
    if window is not None:
        keep = max(0, int(round((window[0] - graph.FX_WINDOW_FADE_S) * rate)))
        fit_db, residual_db = _untouched_fit(rendered[:keep], source[:keep])
        fit_gain_db, diff_db = round(fit_db, 2), round(residual_db, 2)
    reason = _failures(
        [
            (duration_error <= DURATION_TOL_S, "duration is off the clip plus the tail"),
            (
                src_lufs - LUFS_TOL <= out_lufs <= src_lufs + LUFS_MAX_GAIN,
                "loudness is outside the clip's loudness band",
            ),
            (out_peak <= PEAK_MAX_DBFS, "sample peak is above -1.0 dBFS"),
            (
                diff_db is None or diff_db < WINDOW_DIFF_MAX_DBFS,
                "audio before the window changed",
            ),
        ]
    )
    metrics: dict[str, Any] = {
        "duration_s": round(out_duration, 3),
        "duration_error_s": round(duration_error, 3),
        "source_duration_s": round(src_duration, 3),
        "lufs": round(out_lufs, 2),
        "source_lufs": round(src_lufs, 2),
        "peak_dbfs": round(out_peak, 2),
    }
    thresholds: dict[str, Any] = {
        "duration_tol_s": DURATION_TOL_S,
        "lufs_tol": LUFS_TOL,
        "lufs_max_gain": LUFS_MAX_GAIN,
        "peak_max_dbfs": PEAK_MAX_DBFS,
    }
    if diff_db is not None:
        metrics["window_gain_db"] = fit_gain_db
        metrics["window_diff_dbfs"] = diff_db
        thresholds["window_diff_max_dbfs"] = WINDOW_DIFF_MAX_DBFS
    return {
        "passed": reason is None,
        "metrics": metrics,
        "thresholds": thresholds,
        "reason": reason,
    }
