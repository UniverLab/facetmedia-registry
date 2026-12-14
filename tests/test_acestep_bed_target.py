"""Tests for ``acestep.bed`` ``target-duration`` extension and silence verification."""

from __future__ import annotations

import importlib.util
import io
import math
import subprocess
import sys
import types
import wave
from pathlib import Path
from typing import Any

import numpy
import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER_PATH = ROOT / "packages" / "acestep" / "runner.py"
CAPTION = (
    "Warm chamber strings and soft piano, acoustic instruments only. "
    "No drums, no percussion, no bass beat, no synthesizers."
)
PEAK_MAX_DBFS = -0.9
STEREO_CHANNELS = 2
PCM_16_WIDTH = 2
STEREO_RATE_HZ = 44100
BODY_TOLERANCE_S = 0.05
MID_BUILD_CALL = 2
COPIES_20_TO_100 = 6
COPIES_30_TO_31 = 2


def _load_runner() -> Any:
    """Load ``packages/acestep/runner.py`` once with a minimal SDK stub."""
    cached = sys.modules.get("acestep_bed_runner_under_test")
    if cached is not None:
        return cached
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
    previous = sys.modules.get("facet_runner_sdk")
    sys.modules["facet_runner_sdk"] = sdk
    try:
        spec = importlib.util.spec_from_file_location("acestep_bed_runner_under_test", RUNNER_PATH)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules["acestep_bed_runner_under_test"] = module
        spec.loader.exec_module(module)
        return module
    finally:
        if previous is not None:
            sys.modules["facet_runner_sdk"] = previous


def _make_audio_double() -> Any:
    """Channel-preserving ``audiopreview`` double backed by wave + numpy."""
    mod = types.ModuleType("audiopreview_double")

    def read_wav(path: Path) -> tuple[numpy.ndarray, int]:
        with wave.open(str(path), "rb") as reader:
            rate = reader.getframerate()
            count = reader.getnchannels()
            raw = reader.readframes(reader.getnframes())
        data = numpy.frombuffer(raw, dtype="<i2").astype(numpy.float64) / 32768.0
        if count > 1:
            data = data.reshape(-1, count)
        return data, int(rate)

    def write_wav(path: Path, samples: numpy.ndarray, rate: int) -> None:
        n_channels = 1 if samples.ndim == 1 else int(samples.shape[1])
        pcm = (numpy.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
        with wave.open(str(path), "wb") as writer:
            writer.setnchannels(n_channels)
            writer.setsampwidth(2)
            writer.setframerate(int(rate))
            writer.writeframes(pcm.tobytes())

    def duration_s(samples: numpy.ndarray, rate: int) -> float:
        return len(samples) / rate if rate else 0.0

    def channels(samples: numpy.ndarray) -> int:
        return 1 if samples.ndim == 1 else int(samples.shape[1])

    def _db(level: float) -> float:
        return 20.0 * math.log10(level) if level > 0.0 else -160.0

    def peak_dbfs(samples: numpy.ndarray) -> float:
        return _db(float(numpy.max(numpy.abs(samples)))) if len(samples) else -160.0

    def integrated_lufs(samples: numpy.ndarray, rate: int) -> float:
        del rate
        mono = samples if samples.ndim == 1 else samples.mean(axis=1)
        return _db(float(numpy.sqrt(numpy.mean(numpy.square(mono))))) if len(mono) else -160.0

    def normalize(samples: numpy.ndarray, rate: int, target_lufs: float) -> numpy.ndarray:
        gain_db = target_lufs - integrated_lufs(samples, rate)
        headroom_db = -1.0 - peak_dbfs(samples)
        applied = min(gain_db, headroom_db)
        return samples * (10.0 ** (applied / 20.0))

    mod.read_wav = read_wav  # type: ignore[attr-defined]
    mod.write_wav = write_wav  # type: ignore[attr-defined]
    mod.duration_s = duration_s  # type: ignore[attr-defined]
    mod.channels = channels  # type: ignore[attr-defined]
    mod.peak_dbfs = peak_dbfs  # type: ignore[attr-defined]
    mod.integrated_lufs = integrated_lufs  # type: ignore[attr-defined]
    mod.normalize = normalize  # type: ignore[attr-defined]
    return mod


def _wav_bytes(
    segments: list[tuple[float, float]],
    *,
    rate: int = 16000,
    n_channels: int = 1,
    freq: float = 440.0,
) -> bytes:
    """Synthesise 16-bit PCM WAV bytes from ``(duration_s, amplitude)`` segments."""
    chunks: list[numpy.ndarray] = []
    for seg_s, amp in segments:
        count = int(round(seg_s * rate))
        t = numpy.arange(count, dtype=numpy.float64) / rate
        if n_channels == 1:
            chunks.append(amp * numpy.cos(2.0 * math.pi * freq * t))
        else:
            cols = [
                amp * numpy.cos(2.0 * math.pi * (freq + 110.0 * idx) * t)
                for idx in range(n_channels)
            ]
            chunks.append(numpy.stack(cols, axis=1))
    samples = numpy.concatenate(chunks, axis=0)
    pcm = (numpy.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as writer:
        writer.setnchannels(n_channels)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(pcm.tobytes())
    return buf.getvalue()


def _req(
    tmp_path: Path,
    inputs: dict[str, Any],
    *,
    assets: list[Path] | None = None,
) -> Any:
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    return types.SimpleNamespace(
        capability="acestep.bed",
        inputs=inputs,
        out_dir=out_dir,
        piece_dir=tmp_path,
        assets=assets or [],
        depth="quick",
    )


def _setup_run(monkeypatch: pytest.MonkeyPatch, wav_bytes: bytes) -> tuple[Any, Any, list[float]]:
    runner = _load_runner()
    audio = _make_audio_double()
    calls: list[float] = []

    def fake_download(caption: str, duration: float, sent: dict[str, Any]) -> bytes:
        del caption, sent
        calls.append(duration)
        return wav_bytes

    monkeypatch.setattr(runner, "_audio", lambda: audio)
    monkeypatch.setattr(runner, "_download_asset", fake_download)
    return runner, audio, calls


def test_silent_at_20s_extends_fades_preserves_stereo_and_passes_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wav_bytes = _wav_bytes(
        [(20.0, 0.35), (10.0, 0.0)], rate=STEREO_RATE_HZ, n_channels=STEREO_CHANNELS
    )
    runner, audio, calls = _setup_run(monkeypatch, wav_bytes)
    target = 60.0
    inputs = {"caption": CAPTION, "name": "bed20", "duration": 30, "target-duration": target}
    result = runner.run(_req(tmp_path, inputs))
    out_wav = tmp_path / "out" / "bed20.wav"
    assert calls == [30.0]
    assert out_wav.is_file()
    assert not (tmp_path / "out" / "bed20.render.wav").exists()
    assert result["assets"][0]["params"]["target-duration"] == target

    with wave.open(str(out_wav), "rb") as reader:
        assert reader.getnchannels() == STEREO_CHANNELS
        assert reader.getsampwidth() == PCM_16_WIDTH
        assert reader.getframerate() == STEREO_RATE_HZ

    samples, rate = audio.read_wav(out_wav)
    assert abs(audio.duration_s(samples, rate) - target) <= 1.0
    assert audio.peak_dbfs(samples) <= PEAK_MAX_DBFS
    body_rms = float(numpy.sqrt(numpy.mean(numpy.square(samples[50 * rate : 55 * rate]))))
    tail_rms = float(numpy.sqrt(numpy.mean(numpy.square(samples[int(59.9 * rate) :]))))
    assert tail_rms < body_rms * 0.15

    verdict = runner.verify(_req(tmp_path, inputs, assets=[out_wav]))
    assert verdict["assets"][0]["passed"] is True


def test_no_silence_uses_whole_render(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wav_bytes = _wav_bytes([(30.0, 0.35)], rate=16000, n_channels=1)
    runner, audio, _ = _setup_run(monkeypatch, wav_bytes)
    windows: list[tuple[float, float]] = []
    real_build = runner._build_bed

    def spy_build(render: Path, start: float, end: float, target: float, tmp: Path) -> Path:
        windows.append((start, end))
        return real_build(render, start, end, target, tmp)

    monkeypatch.setattr(runner, "_build_bed", spy_build)
    inputs = {"caption": CAPTION, "name": "full", "duration": 30, "target-duration": 45.0}
    runner.run(_req(tmp_path, inputs))
    assert windows == [(0.0, 30.0)]
    out_wav = tmp_path / "out" / "full.wav"
    samples, rate = audio.read_wav(out_wav)
    assert abs(audio.duration_s(samples, rate) - 45.0) <= 1.0


def test_leading_half_second_silence_gives_29_5s_body_and_passes_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wav_bytes = _wav_bytes([(0.5, 0.0), (29.5, 0.35)], rate=16000, n_channels=1)
    runner, _audio, _ = _setup_run(monkeypatch, wav_bytes)
    bodies: list[float] = []
    real_build = runner._build_bed

    def spy_build(render: Path, start: float, end: float, target: float, tmp: Path) -> Path:
        bodies.append(end - start)
        return real_build(render, start, end, target, tmp)

    monkeypatch.setattr(runner, "_build_bed", spy_build)
    inputs = {"caption": CAPTION, "name": "lead", "duration": 30, "target-duration": 45.0}
    runner.run(_req(tmp_path, inputs))
    assert len(bodies) == 1
    assert abs(bodies[0] - 29.5) < BODY_TOLERANCE_S
    verdict = runner.verify(_req(tmp_path, inputs, assets=[tmp_path / "out" / "lead.wav"]))
    assert verdict["assets"][0]["passed"] is True


def test_all_silent_render_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wav_bytes = _wav_bytes([(30.0, 0.0)])
    runner, _audio, _ = _setup_run(monkeypatch, wav_bytes)
    inputs = {"caption": CAPTION, "name": "dead", "duration": 30, "target-duration": 45.0}
    with pytest.raises(ValueError, match="too little music"):
        runner.run(_req(tmp_path, inputs))
    assert not (tmp_path / "out" / "dead.render.wav").exists()
    assert not (tmp_path / "out" / "dead.wav").exists()


def test_silence_from_2s_is_refused_with_position(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wav_bytes = _wav_bytes([(2.0, 0.35), (28.0, 0.0)])
    runner, _audio, _ = _setup_run(monkeypatch, wav_bytes)
    inputs = {"caption": CAPTION, "name": "short", "duration": 30, "target-duration": 45.0}
    with pytest.raises(ValueError, match="too little music") as exc_info:
        runner.run(_req(tmp_path, inputs))
    assert "2.0" in str(exc_info.value)
    assert not (tmp_path / "out" / "short.render.wav").exists()
    assert not (tmp_path / "out" / "short.wav").exists()


def test_short_dip_at_minus_60_dbfs_builds_and_passes_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dip_amp = 10.0 ** (-60.0 / 20.0)
    wav_bytes = _wav_bytes([(10.0, 0.35), (0.3, dip_amp), (19.7, 0.35)])
    runner, _audio, _ = _setup_run(monkeypatch, wav_bytes)
    inputs = {"caption": CAPTION, "name": "dip", "duration": 30, "target-duration": 45.0}
    runner.run(_req(tmp_path, inputs))
    out_wav = tmp_path / "out" / "dip.wav"
    assert out_wav.is_file()
    verdict = runner.verify(_req(tmp_path, inputs, assets=[out_wav]))
    assert verdict["assets"][0]["passed"] is True


def test_ffmpeg_mid_build_failure_raises_tail_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wav_bytes = _wav_bytes([(30.0, 0.35)])
    runner, _audio, _ = _setup_run(monkeypatch, wav_bytes)
    real_subproc = runner.subprocess.run
    call_count = 0
    long_stderr = ("A" * 500) + ("Z" * 400)

    def flaky_subproc(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        nonlocal call_count
        call_count += 1
        if call_count == MID_BUILD_CALL:
            return subprocess.CompletedProcess(cmd, 1, "", long_stderr)
        return real_subproc(cmd, **kwargs)

    monkeypatch.setattr(runner.subprocess, "run", flaky_subproc)
    inputs = {"caption": CAPTION, "name": "failff", "duration": 30, "target-duration": 45.0}
    with pytest.raises(RuntimeError) as exc_info:
        runner.run(_req(tmp_path, inputs))
    assert "Z" * 400 in str(exc_info.value)
    assert "A" not in str(exc_info.value)
    assert not (tmp_path / "out" / "failff.render.wav").exists()
    assert not (tmp_path / "out" / "failff.wav").exists()


def test_silences_non_zero_exit_raises_last_400_chars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _load_runner()
    stderr = ("head-" * 100) + ("tail!" * 80)

    def fake_subproc(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        del args, kwargs
        return subprocess.CompletedProcess(["ffmpeg"], 1, "", stderr)

    monkeypatch.setattr(runner.subprocess, "run", fake_subproc)
    with pytest.raises(RuntimeError) as exc_info:
        runner._silences(tmp_path / "missing.wav")
    msg = str(exc_info.value)
    assert stderr[-400:] in msg
    assert "head-" not in msg


def test_faked_built_bed_silence_raises_with_seed_and_leaves_no_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wav_bytes = _wav_bytes([(30.0, 0.35)])
    runner, _audio, calls = _setup_run(monkeypatch, wav_bytes)
    real_silences = runner._silences

    def fake_silences(path: Path) -> list[tuple[float, float | None]]:
        if path.name == "bed.wav":
            return [(20.0, 22.0)]
        return real_silences(path)

    monkeypatch.setattr(runner, "_silences", fake_silences)
    inputs = {"caption": CAPTION, "name": "badbed", "duration": 30, "target-duration": 60.0}
    with pytest.raises(RuntimeError) as exc_info:
        runner.run(_req(tmp_path, inputs))
    msg = str(exc_info.value)
    assert calls == [30.0]
    assert "20" in msg
    assert "60" in msg
    assert "seed" in msg.lower()
    assert not (tmp_path / "out" / "badbed.wav").exists()
    assert not (tmp_path / "out" / "badbed.render.wav").exists()


def test_handmade_bed_with_early_silence_fails_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _load_runner()
    audio = _make_audio_double()
    monkeypatch.setattr(runner, "_audio", lambda: audio)
    bed_path = tmp_path / "handmade.wav"
    bed_path.write_bytes(_wav_bytes([(57.0, 0.25), (1.0, 0.0), (2.0, 0.25)]))
    inputs = {"caption": CAPTION, "name": "handmade", "duration": 30, "target-duration": 60.0}
    verdict = runner.verify(_req(tmp_path, inputs, assets=[bed_path]))
    asset = verdict["assets"][0]
    assert asset["passed"] is False
    assert "57" in asset["metrics"]["reason"]
    assert "60" in asset["metrics"]["reason"]


@pytest.mark.parametrize(
    ("duration", "target"),
    [(30, 30), (30, 301), (5, 60)],
)
def test_invalid_target_and_duration_combinations_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, duration: float, target: float
) -> None:
    runner, _audio, calls = _setup_run(monkeypatch, b"")
    inputs = {
        "caption": CAPTION,
        "name": "badinput",
        "duration": duration,
        "target-duration": target,
    }
    with pytest.raises(ValueError):
        runner.run(_req(tmp_path, inputs))
    with pytest.raises(ValueError):
        runner.verify(_req(tmp_path, inputs))
    assert calls == []


def test_missing_ffmpeg_refused_before_render_and_in_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, _audio, calls = _setup_run(monkeypatch, b"")
    monkeypatch.setattr(runner.shutil, "which", lambda _cmd: None)
    inputs = {"caption": CAPTION, "name": "noff", "duration": 30, "target-duration": 60.0}
    expected = "ffmpeg is not on PATH; install it with your package manager"
    with pytest.raises(RuntimeError, match=expected):
        runner.run(_req(tmp_path, inputs))
    with pytest.raises(RuntimeError, match=expected):
        runner.verify(_req(tmp_path, inputs))
    assert calls == []


def test_without_target_duration_ffmpeg_is_not_required(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wav_bytes = _wav_bytes([(30.0, 0.35)])
    runner, _audio, calls = _setup_run(monkeypatch, wav_bytes)
    monkeypatch.setattr(runner.shutil, "which", lambda _cmd: None)
    inputs = {"caption": CAPTION, "name": "shortok", "duration": 30}
    runner.run(_req(tmp_path, inputs))
    out_wav = tmp_path / "out" / "shortok.wav"
    assert out_wav.is_file()
    assert calls == [30.0]
    verdict = runner.verify(_req(tmp_path, inputs, assets=[out_wav]))
    assert verdict["assets"][0]["passed"] is True


def test_copy_count_formula() -> None:
    runner = _load_runner()
    assert runner._copy_count(20.0, 100.0) == COPIES_20_TO_100
    assert runner._copy_count(30.0, 31.0) == COPIES_30_TO_31
