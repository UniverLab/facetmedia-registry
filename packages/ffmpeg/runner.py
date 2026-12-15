"""The ffmpeg package runner: loudness, mixing and conversion with the bundled binary.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull): ``run`` executes the requested capability
(``clean``, ``normalize``, ``mix`` or ``convert``) with the static FFmpeg binary
imageio-ffmpeg bundles, ``verify`` re-measures the outputs with soundfile
and pyloudnorm, ``preview`` writes the audio preview file, ``doctor``
checks the tool at ``quick`` and ``full`` depth.

The command builders and the loudnorm parser live in ``graph`` (pure,
stdlib-only, unit-tested); the signal measurements live in ``audiopreview``,
the registry's shared module pulled into the environment as
``facet_lib.audiopreview``. The bundled binary ships no ffprobe:
every measurement decodes to a 32-bit float WAV and goes through
soundfile and pyloudnorm. Heavy imports go through ``importlib`` inside
the functions, so a broken environment still lets the doctor report
*which* import fails instead of dying on a top-level import.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import json
import math
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fx
import graph
from facet_lib import audiopreview, snapwords
from facet_runner_sdk import Request, Runner

runner = Runner()

#: The manifest's verify thresholds, repeated here so a run never drifts from them.
LUFS_TOL = 1.0
#: verify: the measurement margin above the peak ceiling, in dBFS.
PEAK_MARGIN_DB = 0.1
#: verify: duration tolerance for normalize and convert, and for the mix.
DURATION_TOL_S = 0.02
MIX_DURATION_TOL_S = 0.05
#: verify: the mix peak ceiling in dBFS (its alimiter sits at -1 dBFS).
MIX_PEAK_CEILING_DBFS = -0.9
#: The mix's own loudnorm defaults: the normalize capability's, at 48 kHz.
MIX_TRUE_PEAK_DB = -1.5
MIX_RATE_HZ = 48000
#: The piece defaults the manifest fills (repeated here for records and verify).
DEFAULT_TARGET_LUFS = -16.0
DEFAULT_TRUE_PEAK_DB = -1.5
DEFAULT_BITRATE_KBPS = 128
#: The clean defaults: the manifest's high-pass cutoff and its output channel count.
CLEAN_HIGHPASS_HZ = 80
CLEAN_CHANNELS = "1"
#: clean: how far the 2-channel L/R RMS levels must differ to pick a side.
SIDE_ISOLATION_DB = 18.0
#: The channel counts the clean detector distinguishes.
MONO_CHANNELS = 1
STEREO_CHANNELS = 2
#: Every ffmpeg call: its own process group, no stdin, banners off, overwrite.
FFMPEG_FLAGS = ("-nostdin", "-hide_banner", "-y")
#: The stderr tail a failed ffmpeg call reports as the runner error.
STDERR_TAIL_CHARS = 2000
#: The doctor's throwaway roundtrip: one second of 440 Hz sine via lavfi.
DOCTOR_SINE = "sine=frequency=440:duration=1"
#: _limited_trim: the loudness window (LU) that ends the correction loop.
TRIM_TOL_LUFS = 0.5
#: _limited_trim: gains closer than this count as unchanged for the slope.
TRIM_GAIN_EPS = 1e-6
DOCTOR_RATE_HZ = 48000
#: Imports the doctor proves, with the distribution each comes from.
DOCTOR_IMPORTS = (
    ("numpy", "numpy"),
    ("pyloudnorm", "pyloudnorm"),
    ("soundfile", "soundfile"),
)
#: Mime type per format.
MIME = {"wav": "audio/wav", "flac": "audio/flac", "mp3": "audio/mpeg", "ogg": "audio/ogg"}
#: One verb of this runner per capability; anything else is a manifest bug.
CAPABILITY_VERBS: dict[str, Callable[[dict[str, Any], Path], list[dict[str, Any]]]] = {}


def _exe() -> str:
    """The bundled static FFmpeg binary (imageio-ffmpeg ships it in its wheel)."""
    imageio_ffmpeg = importlib.import_module("imageio_ffmpeg")
    return str(imageio_ffmpeg.get_ffmpeg_exe())


def _ffmpeg(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """One ffmpeg call in its own process group; a non-zero exit is the runner error."""
    done = subprocess.run(
        [_exe(), *FFMPEG_FLAGS, *args],
        capture_output=True,
        text=True,
        start_new_session=True,
        check=False,
    )
    if done.returncode != 0:
        tail = (done.stderr or "")[-STDERR_TAIL_CHARS:].strip()
        raise RuntimeError(f"ffmpeg exited {done.returncode}: {tail}")
    return done


@lru_cache(maxsize=1)
def _version_text() -> str:
    """The bundled binary's ``-version`` output, run once per process."""
    return _ffmpeg(["-version"]).stdout


def _tool() -> dict[str, str]:
    """The record's tool: the binary's own -version line, never a system ffmpeg."""
    return {"name": "ffmpeg", "version": graph.version_line(_version_text())}


def _capability(req: Request) -> str:
    """The bare capability name (clean, normalize, mix, convert) this request asked for."""
    return req.capability.rsplit(".", 1)[-1]


def _measure(path: Path, tmp: Path, tag: str) -> dict[str, Any]:
    """Decode to 32-bit float WAV and measure: duration, rate, channels, loudness, peak."""
    tmp.mkdir(parents=True, exist_ok=True)
    decoded = tmp / f"{tag}.measure.wav"
    _ffmpeg(graph.measure_args(path, decoded))
    samples, rate = audiopreview.read_wav(decoded)
    return {
        "duration_s": round(audiopreview.duration_s(samples, rate), 3),
        "sample_rate_hz": rate,
        "channels": audiopreview.channels(samples),
        "lufs": round(audiopreview.integrated_lufs(samples, rate), 2),
        "peak_dbfs": round(audiopreview.peak_dbfs(samples), 2),
    }


class _Trim(NamedTuple):
    """The bounded-trim loop's state: the gain to try and the last measured pair."""

    gain_db: float
    prev_gain_db: float
    prev_lufs: float
    channels: int | None


def _two_pass(
    source: Path,
    out: Path,
    target_lufs: float,
    true_peak_db: float,
    rate: int,
    tmp: Path,
    channels: int | None = None,
) -> None:
    """The two loudnorm passes: measure the source untouched, then gain it linearly.

    When the gain the target needs would push the projected true peak over the
    ceiling, linear loudnorm cannot run: fall back to bounded trimming, a plain
    volume gain plus the lookahead limiter corrected over up to four attempts.
    """
    done = _ffmpeg(
        [
            "-i",
            str(source),
            "-af",
            graph.measure_chain(target_lufs, true_peak_db),
            "-f",
            "null",
            "-",
        ]
    )
    measured = graph.loudnorm_json(done.stderr)
    needed_gain = target_lufs - float(measured["input_i"])
    projected_tp = float(measured["input_tp"]) + needed_gain
    if (
        not math.isfinite(needed_gain)
        or not math.isfinite(projected_tp)
        or projected_tp <= true_peak_db
    ):
        _ffmpeg(
            graph.normalize_args(source, out, target_lufs, true_peak_db, measured, rate, channels)
        )
        return
    _limited_trim(
        source,
        out,
        target_lufs,
        true_peak_db,
        rate,
        tmp,
        _Trim(needed_gain, 0.0, float(measured["input_i"]), channels),
    )


def _limited_trim(
    source: Path,
    out: Path,
    target_lufs: float,
    true_peak_db: float,
    rate: int,
    tmp: Path,
    trim: _Trim,
) -> None:
    """Trim toward the target under the peak ceiling: gain, limit, re-measure, correct.

    Each attempt writes ``out`` with ``volume`` + ``alimiter`` and measures it;
    the next gain corrects by the loudness error over the slope the limiter
    actually delivered (clamped to [0.2, 1.0], 1.0 when it crushed the gain).
    """
    gain, prev_gain, prev_lufs = trim.gain_db, trim.prev_gain_db, trim.prev_lufs
    for step in range(4):
        _ffmpeg(graph.limited_normalize_args(source, out, gain, true_peak_db, rate, trim.channels))
        current = float(_measure(out, tmp, f"trim-{step}")["lufs"])
        if abs(target_lufs - current) <= TRIM_TOL_LUFS:
            return
        if abs(gain - prev_gain) > TRIM_GAIN_EPS and current > prev_lufs:
            slope = max(0.2, min(1.0, (current - prev_lufs) / (gain - prev_gain)))
        else:
            slope = 1.0
        prev_gain, prev_lufs = gain, current
        gain = gain + (target_lufs - current) / slope


def _asset(
    name: str,
    file: str,
    mime: str,
    properties: Mapping[str, Any],
    params: Mapping[str, Any],
    inputs: Sequence[Path],
) -> dict[str, Any]:
    """One asset record: the measured properties, the manifest-named params, the inputs."""
    return {
        "file": file,
        "name": name,
        "kind": "audio",
        "mime": mime,
        "properties": dict(properties),
        "params": dict(params),
        "seed": None,
        "inputs": [str(path) for path in inputs],
    }


def _opt_float(params: Mapping[str, Any], key: str) -> float | None:
    value = params.get(key)
    return None if value is None else float(value)


def _opt_int(params: Mapping[str, Any], key: str) -> int | None:
    value = params.get(key)
    return None if value is None else int(value)


def _opt_str(params: Mapping[str, Any], key: str) -> str | None:
    value = params.get(key)
    return None if value is None else str(value)


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    """Execute the capability: normalise, mix or convert with the bundled binary."""
    verb = CAPABILITY_VERBS.get(_capability(req))
    if verb is None:
        known = ", ".join(sorted(CAPABILITY_VERBS))
        raise ValueError(f"{req.capability}: unknown capability (this runner has: {known})")
    return {"tool": _tool(), "assets": verb(dict(req.inputs), req.out_dir)}


def _normalize_clips(params: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every clip with the piece defaults resolved into its own fields."""
    target = float(params.get("target-lufs", DEFAULT_TARGET_LUFS))
    true_peak = float(params.get("true-peak-db", DEFAULT_TRUE_PEAK_DB))
    rate = int(params.get("sample-rate-hz", MIX_RATE_HZ))
    return [
        {
            "name": str(clip["name"]),
            "audio": Path(str(clip["audio"])),
            "target_lufs": target,
            "true_peak_db": true_peak,
            "sample_rate_hz": rate,
        }
        for clip in params.get("clip", [])
    ]


def _run_normalize(params: Mapping[str, Any], out_dir: Path) -> list[dict[str, Any]]:
    return [_normalize_clip(clip, out_dir) for clip in _normalize_clips(params)]


def _normalize_clip(clip: Mapping[str, Any], out_dir: Path) -> dict[str, Any]:
    """One clip: two loudnorm passes to its target, then measured for the record."""
    audio = clip["audio"]
    name = str(clip["name"])
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        out = out_dir / f"{name}.wav"
        _two_pass(
            audio,
            out,
            float(clip["target_lufs"]),
            float(clip["true_peak_db"]),
            int(clip["sample_rate_hz"]),
            tmp,
        )
        properties = _measure(out, tmp, name)
    params = {
        "clip": [{"name": name, "audio": str(audio)}],
        "target-lufs": float(clip["target_lufs"]),
        "true-peak-db": float(clip["true_peak_db"]),
        "sample-rate-hz": str(int(clip["sample_rate_hz"])),
    }
    return _asset(name, out.name, MIME["wav"], properties, params, [audio])


def _rms_db(channel: Any) -> float:
    """One channel's RMS in dBFS, floored so digital silence stays finite."""
    numpy = importlib.import_module("numpy")
    rms = float(numpy.sqrt(numpy.mean(numpy.square(channel))))
    return 20.0 * math.log10(rms + 1e-12)


def _detect_channel(source: Path, tmp: Path) -> str:
    """``left``/``right`` when a mono mic landed on one side only, else ``mix``."""
    tmp.mkdir(parents=True, exist_ok=True)
    decoded = tmp / "detect.measure.wav"
    _ffmpeg(graph.measure_args(source, decoded))
    samples, _rate = audiopreview.read_wav(decoded)
    count = audiopreview.channels(samples)
    if count == MONO_CHANNELS or count > STEREO_CHANNELS:
        return "mix"
    left, right = _rms_db(samples[:, 0]), _rms_db(samples[:, 1])
    if left - right >= SIDE_ISOLATION_DB:
        return "left"
    if right - left >= SIDE_ISOLATION_DB:
        return "right"
    return "mix"


def _clean_audio(params: Mapping[str, Any]) -> dict[str, Any]:
    """The clean piece's fields with the manifest defaults resolved."""
    return {
        "audio": Path(str(params["audio"])),
        "name": str(params["name"]),
        "channel": str(params.get("channel", "auto")),
        "channels": int(params.get("channels", CLEAN_CHANNELS)),
        "denoise": bool(params.get("denoise", True)),
        "highpass_hz": int(params.get("highpass-hz", CLEAN_HIGHPASS_HZ)),
        "target_lufs": float(params.get("target-lufs", DEFAULT_TARGET_LUFS)),
        "true_peak_db": float(params.get("true-peak-db", DEFAULT_TRUE_PEAK_DB)),
        "sample_rate_hz": int(params.get("sample-rate-hz", MIX_RATE_HZ)),
    }


def _run_clean(params: Mapping[str, Any], out_dir: Path) -> list[dict[str, Any]]:
    """Extract the active channel, high-pass and denoise, then two-pass normalise."""
    piece = _clean_audio(params)
    audio = piece["audio"]
    name = str(piece["name"])
    out = out_dir / f"{name}.wav"
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        channel = (
            _detect_channel(audio, tmp) if piece["channel"] == "auto" else str(piece["channel"])
        )
        pre = tmp / f"{name}.pre.wav"
        _ffmpeg(
            graph.clean_pre_args(
                audio,
                pre,
                channel,
                denoise=bool(piece["denoise"]),
                highpass_hz=int(piece["highpass_hz"]),
            )
        )
        _two_pass(
            pre,
            out,
            float(piece["target_lufs"]),
            float(piece["true_peak_db"]),
            int(piece["sample_rate_hz"]),
            tmp,
            int(piece["channels"]),
        )
        properties = _measure(out, tmp, name)
    resolved = _clean_params(piece, channel)
    return [_asset(name, out.name, MIME["wav"], properties, resolved, [audio])]


def _clean_params(piece: Mapping[str, Any], channel: str) -> dict[str, Any]:
    """The clean piece fields under their manifest names, with the channel resolved."""
    return {
        "audio": str(piece["audio"]),
        "name": str(piece["name"]),
        "channel": channel,
        "channels": str(int(piece["channels"])),
        "denoise": bool(piece["denoise"]),
        "highpass-hz": int(piece["highpass_hz"]),
        "target-lufs": float(piece["target_lufs"]),
        "true-peak-db": float(piece["true_peak_db"]),
        "sample-rate-hz": str(int(piece["sample_rate_hz"])),
    }


def _layer_from_param(layer: Mapping[str, Any]) -> dict[str, Any]:
    """One mix layer in snake_case, with highpass_hz passed raw for graph validation."""
    resolved: dict[str, Any] = {
        "audio": Path(str(layer["audio"])),
        "role": str(layer["role"]),
        "gain_db": float(layer.get("gain-db", 0.0)),
        "start_s": float(layer.get("start-s", 0.0)),
    }
    if layer.get("highpass-hz") is not None:
        resolved["highpass_hz"] = layer["highpass-hz"]
    return resolved


def _layers(params: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The piece's layers in snake_case, as the filtergraph builders read them."""
    return [_layer_from_param(layer) for layer in params.get("layer", [])]


def _run_mix(params: Mapping[str, Any], out_dir: Path) -> list[dict[str, Any]]:
    """One filtergraph to ``<name>.raw.wav``, then rename or normalise to ``<name>.wav``."""
    name = str(params["name"])
    layers = _layers(params)
    ducking = bool(params.get("ducking", True))
    duck_db = float(params.get("duck-db", -12.0))
    target = _opt_float(params, "target-lufs")
    inputs = [Path(str(layer["audio"])) for layer in layers]
    filtergraph = graph.mix_filtergraph(layers, ducking, duck_db)
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        raw = tmp / f"{name}.raw.wav"
        _ffmpeg(graph.mix_args(filtergraph, inputs, raw))
        out = out_dir / f"{name}.wav"
        if target is None:
            # move, not rename: /tmp may be another filesystem than the out dir.
            shutil.move(str(raw), str(out))
        else:
            _two_pass(raw, out, target, MIX_TRUE_PEAK_DB, MIX_RATE_HZ, tmp)
        properties = _measure(out, tmp, name)
    return [_asset(name, out.name, MIME["wav"], properties, _mix_params(params), inputs)]


def _layer_to_param(layer: Mapping[str, Any]) -> dict[str, Any]:
    """One mix layer under its manifest names; optional highpass-hz only when given."""
    resolved: dict[str, Any] = {
        "audio": str(layer["audio"]),
        "role": str(layer["role"]),
        "gain-db": float(layer.get("gain-db", 0.0)),
        "start-s": float(layer.get("start-s", 0.0)),
    }
    if layer.get("highpass-hz") is not None:
        resolved["highpass-hz"] = int(layer["highpass-hz"])
    return resolved


def _mix_params(params: Mapping[str, Any]) -> dict[str, Any]:
    """The mix's piece fields under their manifest names; target only when given."""
    resolved: dict[str, Any] = {
        "name": str(params["name"]),
        "layer": [_layer_to_param(layer) for layer in params.get("layer", [])],
        "ducking": bool(params.get("ducking", True)),
        "duck-db": float(params.get("duck-db", -12.0)),
    }
    target = _opt_float(params, "target-lufs")
    if target is not None:
        resolved["target-lufs"] = target
    return resolved


def _cut(params: Mapping[str, Any]) -> tuple[float | None, float | None]:
    """The cut times the cut runs on: ``start-s``/``end-s`` snapped to words when asked.

    With ``snap-words`` the sidecar's word timings move each time to the nearest
    word boundary plus ``snap-margin-s``; without it, the requested times are
    returned unchanged.
    """
    start_s = _opt_float(params, "start-s")
    end_s = _opt_float(params, "end-s")
    snap_words = _opt_str(params, "snap-words")
    if snap_words is None:
        return start_s, end_s
    words = snapwords.load_words(Path(snap_words))
    margin_s = float(params.get("snap-margin-s", snapwords.DEFAULT_MARGIN_S))
    return snapwords.snap_times(start_s, end_s, words, margin_s)


def _run_convert(params: Mapping[str, Any], out_dir: Path) -> list[dict[str, Any]]:
    """Cut, resample and encode with the format's encoder, straight from the source."""
    audio = Path(str(params["audio"]))
    name = str(params["name"])
    fmt = str(params.get("format", "wav"))
    cut = _cut(params)
    channels = _opt_int(params, "channels")
    out = out_dir / f"{name}.{fmt}"
    _ffmpeg(
        graph.convert_args(
            audio,
            out,
            fmt,
            cut,
            _opt_int(params, "sample-rate-hz"),
            channels,
            int(params.get("bitrate-kbps", DEFAULT_BITRATE_KBPS)),
        )
    )
    with tempfile.TemporaryDirectory() as folder:
        properties = _measure(out, Path(folder), name)
    return [_asset(name, out.name, MIME[fmt], properties, _convert_params(params, cut), [audio])]


def _convert_params(
    params: Mapping[str, Any], cut: tuple[float | None, float | None]
) -> dict[str, Any]:
    """The convert piece fields under their manifest names; optionals only when given.

    The requested ``start-s``/``end-s`` stay as the piece wrote them; the cut
    the run applied lands beside them under ``applied-start-s``/``applied-end-s``.
    """
    resolved: dict[str, Any] = {
        "audio": str(params["audio"]),
        "name": str(params["name"]),
        "format": str(params.get("format", "wav")),
        "bitrate-kbps": int(params.get("bitrate-kbps", DEFAULT_BITRATE_KBPS)),
    }
    for key, kind in (
        ("sample-rate-hz", _opt_int),
        ("channels", _opt_str),
        ("start-s", _opt_float),
        ("end-s", _opt_float),
        ("snap-words", _opt_str),
    ):
        value = kind(params, key)
        if value is not None:
            resolved[key] = value
    if params.get("snap-words") is not None:
        resolved["snap-margin-s"] = float(params.get("snap-margin-s", snapwords.DEFAULT_MARGIN_S))
    applied_start, applied_end = cut
    if applied_start is not None:
        resolved["applied-start-s"] = applied_start
    if applied_end is not None:
        resolved["applied-end-s"] = applied_end
    return resolved


def _run_fx(params: Mapping[str, Any], out_dir: Path) -> list[dict[str, Any]]:
    """Reverb each clip, whole or windowed, into ``<name>.wav``; the record keeps the piece."""
    room = str(params["room"])
    wet = float(params.get("wet", fx.FX_DEFAULT_WET))
    outs = fx.render_clips(params, out_dir, _ffmpeg)
    assets = []
    for out in outs:
        clip = fx.clip_params(params, out.stem)
        with tempfile.TemporaryDirectory() as folder:
            properties = _measure(out, Path(folder), out.stem)
        record = {"room": room, "wet": wet, "clip": [dict(clip)]}
        assets.append(
            _asset(
                out.stem,
                out.name,
                MIME["wav"],
                properties,
                record,
                [Path(str(clip["audio"]))],
            )
        )
    return assets


def _verify_fx(params: Mapping[str, Any], path: Path, tmp: Path) -> dict[str, Any]:
    """The reverb's own checks: duration plus tail, loudness band, peak, and the untouched part."""
    result = fx.verify_fx(params, path, tmp, _ffmpeg)
    entry = _verdict(path.name, bool(result["passed"]), result["metrics"], result["thresholds"])
    if result["reason"] is not None:
        entry["reason"] = result["reason"]
    return entry


CAPABILITY_VERBS.update(
    {
        "normalize": _run_normalize,
        "clean": _run_clean,
        "mix": _run_mix,
        "convert": _run_convert,
        "fx": _run_fx,
    }
)


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    """Re-measure every asset against the capability's acceptance rule."""
    params = dict(req.inputs)
    one = _VERIFIES.get(_capability(req))
    if one is None:
        raise ValueError(f"{req.capability}: no verifier for this capability")
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        entries = [
            one(params, path, tmp / f"asset{index}") for index, path in enumerate(req.assets)
        ]
    return {"assets": entries}


def _verdict(file: str, passed: bool, metrics: Mapping[str, Any], thresholds: Mapping[str, Any]):
    """One verify entry: the four metrics, the thresholds, and what measured them."""
    return {
        "file": file,
        "passed": passed,
        "metrics": dict(metrics),
        "thresholds": dict(thresholds),
        "verifier": f"ffmpeg {graph.version_id(_version_text())} loudnorm",
    }


def _duration_error(props: Mapping[str, Any], expected: float) -> float:
    return round(abs(float(props["duration_s"]) - expected), 3)


def _verify_normalize(params: Mapping[str, Any], path: Path, tmp: Path) -> dict[str, Any]:
    """Within 1 LU of the target, at or under the true-peak ceiling, duration kept."""
    clips = {clip["name"]: clip for clip in _normalize_clips(params)}
    clip = clips.get(path.stem)
    if clip is None:
        raise ValueError(f"{path.name}: no clip named {path.stem!r} in the piece")
    props = _measure(path, tmp, "out")
    source = _measure(clip["audio"], tmp, "src")
    error = _duration_error(props, float(source["duration_s"]))
    metrics = {
        "lufs": props["lufs"],
        "peak_dbfs": props["peak_dbfs"],
        "duration_s": props["duration_s"],
        "duration_error_s": error,
    }
    passed = (
        abs(float(props["lufs"]) - float(clip["target_lufs"])) <= LUFS_TOL
        and float(props["peak_dbfs"]) <= float(clip["true_peak_db"]) + PEAK_MARGIN_DB
        and error <= DURATION_TOL_S
    )
    return _verdict(path.name, passed, metrics, {"lufs_tol": LUFS_TOL})


def _verify_clean(params: Mapping[str, Any], path: Path, tmp: Path) -> dict[str, Any]:
    """Within 1 LU of the target, under the ceiling, same duration, channels and rate asked."""
    piece = _clean_audio(params)
    props = _measure(path, tmp, "out")
    source = _measure(piece["audio"], tmp, "src")
    error = _duration_error(props, float(source["duration_s"]))
    metrics = {
        "lufs": props["lufs"],
        "peak_dbfs": props["peak_dbfs"],
        "duration_s": props["duration_s"],
        "duration_error_s": error,
    }
    passed = (
        abs(float(props["lufs"]) - float(piece["target_lufs"])) <= LUFS_TOL
        and float(props["peak_dbfs"]) <= float(piece["true_peak_db"]) + PEAK_MARGIN_DB
        and error <= DURATION_TOL_S
        and int(props["channels"]) == int(piece["channels"])
        and int(props["sample_rate_hz"]) == int(piece["sample_rate_hz"])
    )
    return _verdict(path.name, passed, metrics, {"lufs_tol": LUFS_TOL})


def _verify_mix(params: Mapping[str, Any], path: Path, tmp: Path) -> dict[str, Any]:
    """Duration from the longest delayed layer, peak at or under -0.9 dBFS, target loudness."""
    layers = _layers(params)
    ends = [
        float(layer["start_s"]) + float(_measure(Path(layer["audio"]), tmp, f"s{i}")["duration_s"])
        for i, layer in enumerate(layers)
    ]
    props = _measure(path, tmp, "out")
    error = _duration_error(props, max(ends))
    metrics = {
        "lufs": props["lufs"],
        "peak_dbfs": props["peak_dbfs"],
        "duration_s": props["duration_s"],
        "duration_error_s": error,
    }
    target = _opt_float(params, "target-lufs")
    loudness_ok = target is None or abs(float(props["lufs"]) - target) <= LUFS_TOL
    passed = (
        error <= MIX_DURATION_TOL_S
        and float(props["peak_dbfs"]) <= MIX_PEAK_CEILING_DBFS
        and loudness_ok
    )
    return _verdict(path.name, passed, metrics, {"lufs_tol": LUFS_TOL})


def _verify_convert(params: Mapping[str, Any], path: Path, tmp: Path) -> dict[str, Any]:
    """The decoded output has the requested rate and channels, and keeps the wanted span."""
    source = _measure(Path(str(params["audio"])), tmp, "src")
    props = _measure(path, tmp, "out")
    error = _duration_error(props, _wanted_duration(params, float(source["duration_s"])))
    metrics = {
        "lufs": props["lufs"],
        "peak_dbfs": props["peak_dbfs"],
        "duration_s": props["duration_s"],
        "duration_error_s": error,
    }
    fmt = str(params.get("format", "wav"))
    requested_rate = _opt_int(params, "sample-rate-hz")
    # ogg always decodes at 48000 (libopus), whatever the piece asked for.
    expected_rate = (
        MIX_RATE_HZ if fmt == "ogg" else (requested_rate or int(source["sample_rate_hz"]))
    )
    requested_channels = _opt_int(params, "channels")
    expected_channels = requested_channels or int(source["channels"])
    passed = (
        int(props["sample_rate_hz"]) == expected_rate
        and int(props["channels"]) == expected_channels
        and error <= DURATION_TOL_S
    )
    return _verdict(path.name, passed, metrics, {})


def _wanted_duration(params: Mapping[str, Any], source_s: float) -> float:
    """end_s - start_s when cut both ways, one side when cut once, else the source.

    The applied cut, not the requested one: with ``snap-words`` the times move
    to word boundaries and the verify rule must measure the span the run wrote.
    """
    start_s, end_s = _cut(params)
    start = start_s or 0.0
    if end_s is None:
        return max(source_s - start, 0.0)
    return max(end_s - start, 0.0)


_VERIFIES: dict[str, Callable[[Mapping[str, Any], Path, Path], dict[str, Any]]] = {
    "normalize": _verify_normalize,
    "clean": _verify_clean,
    "mix": _verify_mix,
    "convert": _verify_convert,
    "fx": _verify_fx,
}


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    """Write ``<asset>.preview.json`` for every asset, decoded through the bundled ffmpeg."""
    params = dict(req.inputs)
    cap = _capability(req)
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        entries = []
        for index, path in enumerate(req.assets):
            preview_name = f"{path.name}.preview.json"
            data = _preview_data(cap, params, path, tmp / f"asset{index}")
            (req.out_dir / preview_name).write_text(
                json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
            )
            entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _preview_data(cap: str, params: Mapping[str, Any], path: Path, tmp: Path) -> dict[str, Any]:
    """The audio preview file: waveform, loudness and silences, no speech section."""
    tmp.mkdir(parents=True, exist_ok=True)
    decoded = tmp / "preview.measure.wav"
    _ffmpeg(graph.measure_args(path, decoded))
    samples, rate = audiopreview.read_wav(decoded)
    lufs = audiopreview.integrated_lufs(samples, rate)
    peak = audiopreview.peak_dbfs(samples)
    duration = audiopreview.duration_s(samples, rate)
    return {
        "preview": 1,
        "kind": "audio",
        "summary": _summary(cap, params, duration, lufs, peak),
        "duration_s": round(duration, 3),
        "sample_rate_hz": rate,
        "channels": audiopreview.channels(samples),
        "waveform": audiopreview.waveform(samples),
        "loudness": {
            "integrated_lufs": round(lufs, 2),
            "peak_dbfs": round(peak, 2),
            "target_lufs": _target_lufs(cap, params),
            "momentary": {
                "step_s": 0.1,
                "window_s": 0.4,
                "lufs": audiopreview.momentary(samples, rate),
            },
        },
        "silences": audiopreview.silences(samples, rate),
        "clipped_samples": audiopreview.clipped_samples(samples),
        **_cut_preview(cap, params),
    }


def _cut_preview(cap: str, params: Mapping[str, Any]) -> dict[str, Any]:
    """The preview's ``cut``: the requested and the applied times, when the cap cuts.

    ``start-s``/``end-s`` are what the piece asked for; ``applied-start-s``/
    ``applied-end-s`` are what the run wrote after snapping to words, equal to
    the requested ones when no sidecar moved them. A cap without a cut names none.
    """
    if cap != "convert":
        return {}
    requested_start = _opt_float(params, "start-s")
    requested_end = _opt_float(params, "end-s")
    applied_start = _opt_float(params, "applied-start-s")
    applied_end = _opt_float(params, "applied-end-s")
    if applied_start is None:
        applied_start = requested_start
    if applied_end is None:
        applied_end = requested_end
    if requested_start is None and requested_end is None:
        return {}
    return {
        "cut": {
            "requested": {"start_s": requested_start, "end_s": requested_end},
            "applied": {"start_s": applied_start, "end_s": applied_end},
        }
    }


def _target_lufs(cap: str, params: Mapping[str, Any]) -> float | None:
    """The capability's target: normalize's default, mix's when given, never convert's."""
    if cap in {"normalize", "clean"}:
        return float(params.get("target-lufs", DEFAULT_TARGET_LUFS))
    if cap == "mix":
        return _opt_float(params, "target-lufs")
    return None


def _summary(cap: str, params: Mapping[str, Any], duration: float, lufs: float, peak: float) -> str:
    """One line like ``mix · 15.0 s · -16.1 LUFS · peak -1.0 dBFS · bed ducked -12 dB``."""
    text = f"{cap} · {duration:.1f} s · {lufs:.1f} LUFS · peak {peak:.1f} dBFS"
    if cap == "fx":
        wet = float(params.get("wet", fx.FX_DEFAULT_WET))
        text += f" · {params.get('room', '')} room · wet {wet:g}"
    if cap == "mix" and _ducked(params):
        text += f" · bed ducked {float(params.get('duck-db', -12.0)):g} dB"
    return text[:160]


def _ducked(params: Mapping[str, Any]) -> bool:
    """Whether the mix really ducks: ducking on, with at least one bed and one voice."""
    if not bool(params.get("ducking", True)):
        return False
    roles = [str(layer["role"]) for layer in params.get("layer", [])]
    return "bed" in roles and "voice" in roles


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    """Quick: the binary, its encoders, the imports. Full: one normalised sine."""
    checks = [_doctor_binary(), _doctor_encoders(), _doctor_imports()]
    if req.depth == "full":
        checks.append(_doctor_roundtrip())
    return {"checks": checks}


def _verdict_check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    """One doctor check; every failure names the pull that fixes the env."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else "facet pull ffmpeg"}


def _doctor_binary() -> dict[str, Any]:
    """The bundled binary runs ``-version`` and names itself."""
    try:
        text = _version_text()
        build = graph.version_id(text)
    except Exception as exc:  # catch-all: the doctor reports, the verb survives
        return _verdict_check("binary", False, f"the bundled ffmpeg does not run: {exc}")
    if not build:
        return _verdict_check("binary", False, "ffmpeg -version printed no version line")
    return _verdict_check("binary", True, f"ffmpeg {build} at {Path(_exe()).name}")


def _doctor_encoders() -> dict[str, Any]:
    """Every encoder behind the convert format enum is listed by the binary."""
    try:
        listed = graph.encoder_names(_ffmpeg(["-encoders"]).stdout)
    except Exception as exc:  # catch-all: report whatever went wrong
        return _verdict_check("encoders", False, f"ffmpeg -encoders failed: {exc}")
    wanted = sorted(set(graph.CODECS.values()))
    missing = [codec for codec in wanted if codec not in listed]
    if missing:
        return _verdict_check("encoders", False, f"missing encoders: {', '.join(missing)}")
    return _verdict_check("encoders", True, ", ".join(wanted))


def _doctor_imports() -> dict[str, Any]:
    """The three measurement imports, each with its version."""
    found: list[str] = []
    broken: list[str] = []
    for module_name, distribution in DOCTOR_IMPORTS:
        try:
            module = importlib.import_module(module_name)
            found.append(f"{module_name} {getattr(module, '__version__', _version(distribution))}")
        except Exception as exc:  # catch-all: one broken import must not hide the rest
            broken.append(f"{module_name}: {exc}")
    if broken:
        return _verdict_check("imports", False, "; ".join(broken))
    return _verdict_check("imports", True, ", ".join(found))


def _version(distribution: str) -> str:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _doctor_roundtrip() -> dict[str, Any]:
    """Full depth: a 1 s 440 Hz sine normalised to -16 LUFS must measure within 1 LU."""
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            sine = tmp / "sine.wav"
            _ffmpeg(["-f", "lavfi", "-i", DOCTOR_SINE, "-ar", str(DOCTOR_RATE_HZ), str(sine)])
            out = tmp / "sine-normalized.wav"
            _two_pass(sine, out, DEFAULT_TARGET_LUFS, DEFAULT_TRUE_PEAK_DB, DOCTOR_RATE_HZ, tmp)
            measured = float(_measure(out, tmp, "check")["lufs"])
    except Exception as exc:  # catch-all: the check reports, the verb survives
        elapsed = time.monotonic() - started
        return _verdict_check(
            "roundtrip", False, f"the sine roundtrip failed after {elapsed:.1f} s: {exc}"
        )
    elapsed = time.monotonic() - started
    error = abs(measured - DEFAULT_TARGET_LUFS)
    target = f"{DEFAULT_TARGET_LUFS:g}"
    return _verdict_check(
        "roundtrip",
        error <= LUFS_TOL,
        f"1 s 440 Hz sine → {measured:.1f} LUFS (target {target}) in {elapsed:.1f} s",
    )


runner.main()
