"""The moss.sfx levelling chain: rumble filter, compression and trim passes.

The runner levels the generated samples with the real ``ffmpeg`` binary: no
model runs here and nothing touches the network. The pipeline stub below has
the shape of the one ``test_moss_cycle.py`` drives (a ``(1, T)`` wave behind
``detach``/``float``/``cpu``/``numpy``), but it answers fixture waveforms
instead of a sine, so each spec case feeds the levelling directly.

``facet_lib.audiopreview`` is a double with real file IO (``wave`` plus
numpy) and an RMS meter: level-linear, so the trim loop converges, and it
returns ``-inf`` for digital silence — the not-measurable case the runner's
silence and miss branches key on. Every test wraps ``runner._ffmpeg`` with
a counter and recorder that delegates to the real function, and asserts on
the recorded ``-af`` chains.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import math
import re
import sys
import types
import wave
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy
import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER_PATH = ROOT / "packages" / "moss" / "runner.py"

RATE = 48000
TARGET = -23.0
LEVEL_TOL = 0.1
#: At most one first call plus the runner's four trim passes.
MAX_CALLS = 5
#: Receipt duration may drift a filter delay from the fixture length.
DURATION_TOL = 0.01
NAME = "cue"
GIB = 1024**3

#: The double 60 Hz chain the first ffmpeg call must apply, at the -23 target.
EXPECTED_FIRST = (
    "highpass=f=60,highpass=f=60,"
    "acompressor=threshold=-30dB:ratio=3:attack=5:release=120:makeup=1,"
    f"loudnorm=I={TARGET}:TP=-1.5:LRA=11,"
    "alimiter=limit=0.89:level=false"
)
TRIM_RE = re.compile(r"^volume=[+-]\d+\.\d{3}dB,alimiter=limit=0\.89:level=false$")
SILENCE_WARNING = "cue loudness could not be measured (silence)"

#: The fixture the pipeline stub answers with; each test sets it before run.
FIXTURE = {"samples": numpy.zeros(RATE)}
#: Pipeline loads the run performed; the missing-ffmpeg test asserts none.
LOADS: list[dict[str, Any]] = []


def _load_runner() -> Any:
    """The moss runner with the runner SDK stubbed, loaded once per session."""
    cached = sys.modules.get("moss_runner_level")
    if cached is not None:
        return cached
    sdk = sys.modules.get("facet_runner_sdk")
    if sdk is None:
        sdk = types.ModuleType("facet_runner_sdk")

        class Request:
            pass

        class Runner:
            def verb(self, name: str) -> Any:
                def register(function: Any) -> Any:
                    return function

                return register

            def main(self, *args: Any) -> int:
                return 0

        sdk.Request = Request  # type: ignore[attr-defined]
        sdk.Runner = Runner  # type: ignore[attr-defined]
        sys.modules["facet_runner_sdk"] = sdk
    spec = importlib.util.spec_from_file_location("moss_runner_level", RUNNER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["moss_runner_level"] = module
    spec.loader.exec_module(module)
    return module


class _Wave:
    """The pipeline's ``(1, T)`` answer behind ``detach``/``float``/``cpu``."""

    def __init__(self, data: Any) -> None:
        self._data = data

    def __getitem__(self, index: int) -> _Wave:
        return _Wave(self._data[index])

    def detach(self) -> _Wave:
        return self

    def float(self) -> _Wave:
        return self

    def cpu(self) -> _Wave:
        return self

    def numpy(self) -> Any:
        return self._data


class _TorchCuda:
    @staticmethod
    def is_available() -> bool:
        return True

    @staticmethod
    def mem_get_info() -> tuple[int, int]:
        return 4 * GIB, 8 * GIB


class _Dit:
    def parameters(self) -> Any:
        return iter(())

    def buffers(self) -> Any:
        return iter(())


class _Engine:
    def __init__(self) -> None:
        self.dit = _Dit()
        self.device = "cpu"
        self.vram_management_enabled = False


class _Pipeline:
    """The pipeline stub: loads are recorded, calls answer the fixture."""

    sample_rate = RATE

    def __init__(self) -> None:
        self.engine = _Engine()

    @classmethod
    def from_pretrained(cls, path: str, **kwargs: Any) -> _Pipeline:
        LOADS.append({"path": path, "kwargs": kwargs})
        return cls()

    def __call__(self, **kwargs: Any) -> _Wave:
        return _Wave(numpy.stack([FIXTURE["samples"]]))


def _mono(samples: Any) -> Any:
    return samples if samples.ndim == 1 else samples.mean(axis=1)


def _read_wav(path: Path) -> tuple[Any, int]:
    with wave.open(str(path), "rb") as reader:
        rate = reader.getframerate()
        raw = reader.readframes(reader.getnframes())
    return numpy.frombuffer(raw, dtype="<i2").astype(numpy.float64) / 32768.0, rate


def _write_wav(path: Path, samples: Any, rate: int) -> None:
    pcm = (numpy.clip(_mono(samples), -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(int(rate))
        writer.writeframes(pcm.tobytes())


def _integrated_lufs(samples: Any, rate: int) -> float:
    mono = _mono(samples)
    rms = float(numpy.sqrt(numpy.mean(numpy.square(mono)))) if len(mono) else 0.0
    return 20.0 * math.log10(rms) if rms > 0.0 else float("-inf")


def _peak_dbfs(samples: Any) -> float:
    mono = _mono(samples)
    peak = float(numpy.max(numpy.abs(mono))) if len(mono) else 0.0
    return 20.0 * math.log10(peak) if peak > 0.0 else -160.0


def _duration_s(samples: Any, rate: int) -> float:
    return len(samples) / rate if rate else 0.0


def _install_doubles(monkeypatch: pytest.MonkeyPatch) -> None:
    """The torch, pipeline and audio doubles behind the runner's imports."""
    torch = types.ModuleType("torch")
    torch.cuda = _TorchCuda()  # type: ignore[attr-defined]
    torch.bfloat16 = "torch.bfloat16"  # type: ignore[attr-defined]
    torch.__version__ = "2.9.0"
    moss = types.ModuleType("moss_soundeffect_v2")
    moss.__spec__ = importlib.machinery.ModuleSpec("moss_soundeffect_v2", loader=None)
    moss.MossSoundEffectPipeline = _Pipeline  # type: ignore[attr-defined]
    audio = types.ModuleType("facet_lib.audiopreview")
    audio.PEAK_CAP_DBFS = -1.0  # type: ignore[attr-defined]
    audio.read_wav = _read_wav  # type: ignore[attr-defined]
    audio.write_wav = _write_wav  # type: ignore[attr-defined]
    audio.integrated_lufs = _integrated_lufs  # type: ignore[attr-defined]
    audio.peak_dbfs = _peak_dbfs  # type: ignore[attr-defined]
    audio.duration_s = _duration_s  # type: ignore[attr-defined]
    package = types.ModuleType("facet_lib")
    package.__path__ = []  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "moss_soundeffect_v2", moss)
    monkeypatch.setitem(sys.modules, "facet_lib", package)
    monkeypatch.setitem(sys.modules, "facet_lib.audiopreview", audio)


def _inputs(seconds: float) -> dict[str, object]:
    return {"description": "Rain on a tin roof", "seconds": seconds, "name": NAME}


def _run_with_doubles(
    runner: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, samples: Any, seconds: float
) -> tuple[dict[str, Any], list[list[str]], Path]:
    """Run ``runner.run`` using already-installed doubles and record ffmpeg calls."""
    LOADS.clear()
    FIXTURE["samples"] = samples
    calls: list[list[str]] = []
    real = runner._ffmpeg

    def _recording(args: list[str]) -> None:
        calls.append(list(args))
        real(args)

    monkeypatch.setattr(runner, "_ffmpeg", _recording)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    req = SimpleNamespace(
        capability="moss.sfx",
        inputs=_inputs(seconds),
        out_dir=out,
        model_path=lambda _id: str(tmp_path),
    )
    return runner.run(req), calls, out


def _run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, samples: Any, seconds: float
) -> tuple[dict[str, Any], list[list[str]], Path]:
    """One end-to-end run on a fixture; returns the result, ffmpeg calls, out."""
    runner = _load_runner()
    _install_doubles(monkeypatch)
    return _run_with_doubles(runner, monkeypatch, tmp_path, samples, seconds)


def _measured(path: Path) -> float:
    samples, _ = _read_wav(path)
    return _integrated_lufs(samples, RATE)


def _rumble() -> Any:
    t = numpy.arange(2 * RATE) / RATE
    mix = 0.5 * numpy.sin(2 * numpy.pi * 15 * t)
    size = int(0.3 * RATE)
    start = int(0.5 * RATE)
    mix[start : start + size] += (10 ** (-20 / 20)) * numpy.sin(
        2 * numpy.pi * 1000 * t[start : start + size]
    )
    return mix


def _sine_30() -> Any:
    t = numpy.arange(2 * RATE) / RATE
    return (10 ** (-30 / 20)) * numpy.sin(2 * numpy.pi * 1000 * t)


def _burst() -> Any:
    t = numpy.arange(RATE) / RATE
    cue = numpy.zeros_like(t)
    size = int(0.2 * RATE)
    cue[:size] = (10 ** (-20 / 20)) * numpy.sin(2 * numpy.pi * 1000 * t[:size])
    return cue


def _clicks() -> Any:
    cue = numpy.zeros(3 * RATE)
    cue[:: int(0.1 * RATE)] = 1.0
    return cue


def test_rumble_levels_within_tenth_without_warnings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result, _calls, out = _run(monkeypatch, tmp_path, _rumble(), 2.0)
    assert "warnings" not in result
    assert abs(_measured(out / f"{NAME}.wav") - TARGET) <= LEVEL_TOL


def test_quiet_sine_levels_without_warnings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result, _calls, out = _run(monkeypatch, tmp_path, _sine_30(), 2.0)
    assert "warnings" not in result
    assert abs(_measured(out / f"{NAME}.wav") - TARGET) <= LEVEL_TOL


def test_short_burst_levels_without_warnings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result, _calls, out = _run(monkeypatch, tmp_path, _burst(), 1.0)
    assert "warnings" not in result
    assert abs(_measured(out / f"{NAME}.wav") - TARGET) <= LEVEL_TOL


def test_silence_warns_after_one_call(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    result, calls, out = _run(monkeypatch, tmp_path, numpy.zeros(2 * RATE), 2.0)
    assert result["warnings"] == [SILENCE_WARNING]
    assert len(calls) == 1
    props = result["assets"][0]["properties"]
    assert props["lufs_before"] is None
    assert (out / f"{NAME}.wav").is_file()


def test_click_train_returns_closest_with_miss_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result, calls, out = _run(monkeypatch, tmp_path, _clicks(), 3.0)
    assert len(calls) <= MAX_CALLS
    (warning,) = result["warnings"]
    props = result["assets"][0]["properties"]
    heard = props["lufs"]
    assert props["lufs_after"] == heard
    assert props["peak_limited"] is True
    assert abs(heard - TARGET) > LEVEL_TOL
    expected = (
        f"cue leveled to {heard:.2f} LUFS, target {TARGET:.2f}, after {len(calls) - 1} trim passes"
    )
    assert warning == expected
    assert round(_measured(out / f"{NAME}.wav"), 2) == heard


def test_junk_wav_raises_the_ffmpeg_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runner = _load_runner()
    _install_doubles(monkeypatch)
    audio = sys.modules["facet_lib.audiopreview"]
    monkeypatch.setattr(
        audio, "write_wav", lambda path, samples, rate: Path(path).write_bytes(b"not audio")
    )
    FIXTURE["samples"] = _sine_30()
    calls: list[list[str]] = []
    real = runner._ffmpeg

    def _recording(args: list[str]) -> None:
        calls.append(list(args))
        real(args)

    monkeypatch.setattr(runner, "_ffmpeg", _recording)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    req = SimpleNamespace(
        capability="moss.sfx",
        inputs=dict(_inputs(2.0), **{"target-lufs": TARGET}),
        out_dir=out,
        model_path=lambda _id: str(tmp_path),
    )
    with pytest.raises(RuntimeError):
        runner.run(req)
    assert len(calls) == 1


def test_filter_chains_follow_the_documented_order(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _result, calls, _out = _run(monkeypatch, tmp_path, _rumble(), 2.0)
    assert calls, "the run must shell out to ffmpeg"
    first = calls[0]
    assert first[0] == "-i" and first[2] == "-af"
    assert first[3] == EXPECTED_FIRST
    assert first[4:8] == ["-ar", "48000", "-c:a", "pcm_s16le"]
    for trim in calls[1:]:
        assert trim[2] == "-af"
        assert TRIM_RE.match(trim[3]), trim[3]
        assert trim[4:8] == ["-ar", "48000", "-c:a", "pcm_s16le"]
    assert len(calls) <= MAX_CALLS


def test_receipt_carries_post_before_after_and_survives_tmpdir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result, calls, out = _run(monkeypatch, tmp_path, _sine_30(), 2.0)
    properties = result["assets"][0]["properties"]
    assert properties["sample_rate_hz"] == RATE
    assert properties["post"] == "levelled"
    assert properties["lufs_after"] == pytest.approx(properties["lufs"])
    assert properties["lufs_before"] is not None
    assert abs(properties["duration_s"] - 2.0) <= DURATION_TOL
    assert properties["peak_dbfs"] <= -1.0
    assert (out / f"{NAME}.wav").is_file()
    assert not Path(calls[0][1]).exists()


def test_missing_ffmpeg_raises_before_generation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runner = _load_runner()
    _install_doubles(monkeypatch)
    LOADS.clear()
    FIXTURE["samples"] = _sine_30()
    monkeypatch.setattr(runner.shutil, "which", lambda _name: None)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    req = SimpleNamespace(
        capability="moss.sfx",
        inputs=dict(_inputs(2.0), **{"target-lufs": TARGET}),
        out_dir=out,
        model_path=lambda _id: str(tmp_path),
    )
    with pytest.raises(RuntimeError, match="ffmpeg is not on PATH"):
        runner.run(req)
    assert LOADS == []


def test_overwrites_existing_wav_and_nonfinite_trim_stops_passes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runner = _load_runner()
    _install_doubles(monkeypatch)
    audio = sys.modules["facet_lib.audiopreview"]
    missed_lufs = -30.0
    expected_calls = 2
    readings = iter([TARGET, missed_lufs, float("-inf")])
    monkeypatch.setattr(audio, "integrated_lufs", lambda _samples, _rate: next(readings))
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    target_wav = out / f"{NAME}.wav"
    target_wav.write_bytes(b"stale")
    result, calls, _ = _run_with_doubles(runner, monkeypatch, tmp_path, _sine_30(), 2.0)
    assert len(calls) == expected_calls
    assert result["warnings"] == [
        f"cue leveled to {missed_lufs:.2f} LUFS, target {TARGET:.2f}, after 1 trim passes"
    ]
    assert result["assets"][0]["properties"]["lufs"] == missed_lufs
    assert target_wav.read_bytes()[:4] == b"RIFF"


def test_closest_candidate_picks_earliest_on_tie() -> None:
    runner = _load_runner()
    assert runner._pick_candidate([-25.0, -24.0, -22.0, -24.5], TARGET) == 1
    assert runner._pick_candidate([-22.0, -24.0], TARGET) == 0


def test_trim_ffmpeg_failure_raises_without_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runner = _load_runner()
    _install_doubles(monkeypatch)
    FIXTURE["samples"] = _rumble()
    real = runner._ffmpeg
    fail_on_call = 2
    count = 0

    def _fail_on_trim(args: list[str]) -> None:
        nonlocal count
        count += 1
        if count == fail_on_call:
            real(["-i", str(tmp_path / "missing.wav"), str(tmp_path / "out.wav")])
        real(args)

    monkeypatch.setattr(runner, "_ffmpeg", _fail_on_trim)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    req = SimpleNamespace(
        capability="moss.sfx",
        inputs=_inputs(2.0),
        out_dir=out,
        model_path=lambda _id: str(tmp_path),
    )
    with pytest.raises(RuntimeError):
        runner.run(req)
    assert count == fail_on_call
    assert not (out / f"{NAME}.wav").exists()


def test_audiopreview_silence_floor_is_treated_as_unmeasurable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runner = _load_runner()
    _install_doubles(monkeypatch)
    audio = sys.modules["facet_lib.audiopreview"]
    audio.MOMENTARY_FLOOR_LUFS = -70.0  # type: ignore[attr-defined]
    monkeypatch.setattr(audio, "integrated_lufs", lambda _samples, _rate: -80.0)
    result, calls, out = _run_with_doubles(
        runner, monkeypatch, tmp_path, numpy.zeros(2 * RATE), 2.0
    )
    assert result["warnings"] == [SILENCE_WARNING]
    assert len(calls) == 1
    props = result["assets"][0]["properties"]
    assert props["lufs"] is None
    assert props["lufs_before"] is None
    assert props["lufs_after"] is None
    assert (out / f"{NAME}.wav").is_file()
