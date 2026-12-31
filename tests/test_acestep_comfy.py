"""The acestep ComfyUI engine: flow lyrics, silence retry and the -1 dBFS peak.

The flow test pins what the spec fixes: two different captions fill the
same ``lyrics`` while only ``tags`` moves, and the graph loads exactly the
four pinned model files. The silence tests drive ffmpeg for real on short
crafted WAVs: a mid-file stretch counts, a trailing stretch does not. The
retry tests stub only the ComfyUI download and prove the runner keeps the
first clean attempt, keeps the last attempt with the message after four
silent attempts so the existing verification path fails it, and limits hot
peaks while leaving quiet audio alone.
"""

from __future__ import annotations

import importlib.util
import io
import json
import math
import sys
import types
import wave
from pathlib import Path
from typing import Any

import numpy
import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER_PATH = ROOT / "packages" / "acestep" / "runner.py"
FLOW_PATH = ROOT / "packages" / "acestep" / "flows" / "ace15.json"

sys.path.insert(0, str(ROOT))

from lib import comfyclient  # noqa: E402

FIXED_LYRICS = "[Intro]\n\n[Verse]\n\n[Chorus]\n\n[Bridge]\n\n[Chorus]\n\n[Outro]"
MODEL_FILES = (
    "acestep_v1.5_turbo.safetensors",
    "qwen_0.6b_ace15.safetensors",
    "qwen_1.7b_ace15.safetensors",
    "ace_1.5_vae.safetensors",
)
CAPTION_A = "Calm acoustic guitar and soft piano, gentle and warm. No drums, no percussion."
CAPTION_B = "Solo piano and string quartet, slow and tender. No drums, no percussion."
RATE_HZ = 8000
#: The short piece the retry tests render, in seconds.
PIECE_S = 6.0
#: How far a measured silence may miss its crafted length, in seconds.
SILENCE_TOLERANCE_S = 0.15
#: How far a kept duration may miss the piece length, in seconds.
DURATION_TOLERANCE_S = 0.01
#: How far a limited peak may miss -1 dBFS, in decibels.
PEAK_TOLERANCE_DB = 0.05
#: The (steps, cfg) each tier renders the ace15 flow with.
STEPS_2B = 8
CFG_2B = 1.0
STEPS_XL = 12
CFG_XL = 7.0
#: An explicit piece value, winning over either tier default.
EXPLICIT_STEPS = 5
EXPLICIT_GUIDANCE = 2.5
#: Two interior seconds and the seed each retry test starts from.
INTERIOR_S = 2.0
FIRST_SEED = 5


def _load_runner() -> Any:
    """Load ``packages/acestep/runner.py`` with a minimal SDK stub."""
    cached = sys.modules.get("acestep_comfy_runner_under_test")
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
        spec = importlib.util.spec_from_file_location(
            "acestep_comfy_runner_under_test", RUNNER_PATH
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules["acestep_comfy_runner_under_test"] = module
        spec.loader.exec_module(module)
        return module
    finally:
        if previous is not None:
            sys.modules["facet_runner_sdk"] = previous


def _make_audio() -> Any:
    """A small ``audiopreview`` double backed by wave and numpy."""
    mod = types.ModuleType("audiopreview_double")

    def read_wav(path: Path) -> tuple[numpy.ndarray, int]:
        with wave.open(str(path), "rb") as reader:
            rate = reader.getframerate()
            raw = reader.readframes(reader.getnframes())
        return numpy.frombuffer(raw, dtype="<i2").astype(numpy.float64) / 32768.0, rate

    def write_wav(path: Path, samples: numpy.ndarray, rate: int) -> None:
        pcm = (numpy.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
        with wave.open(str(path), "wb") as writer:
            writer.setnchannels(1)
            writer.setsampwidth(2)
            writer.setframerate(int(rate))
            writer.writeframes(pcm.tobytes())

    def duration_s(samples: numpy.ndarray, rate: int) -> float:
        return len(samples) / rate if rate else 0.0

    def peak_dbfs(samples: numpy.ndarray) -> float:
        level = float(numpy.max(numpy.abs(samples))) if len(samples) else 0.0
        return 20.0 * math.log10(level) if level > 0.0 else -160.0

    def integrated_lufs(samples: numpy.ndarray, rate: int) -> float:
        del rate
        level = float(numpy.sqrt(numpy.mean(numpy.square(samples)))) if len(samples) else 0.0
        return 20.0 * math.log10(level) if level > 0.0 else -160.0

    def normalize(samples: numpy.ndarray, rate: int, target: float) -> numpy.ndarray:
        return samples * (10.0 ** ((target - integrated_lufs(samples, rate)) / 20.0))

    mod.read_wav = read_wav  # type: ignore[attr-defined]
    mod.write_wav = write_wav  # type: ignore[attr-defined]
    mod.duration_s = duration_s  # type: ignore[attr-defined]
    mod.peak_dbfs = peak_dbfs  # type: ignore[attr-defined]
    mod.integrated_lufs = integrated_lufs  # type: ignore[attr-defined]
    mod.normalize = normalize  # type: ignore[attr-defined]
    return mod


def _wav_bytes(segments: list[tuple[float, float]], rate: int = RATE_HZ) -> bytes:
    """Synthesise 16-bit mono PCM WAV bytes from ``(duration_s, amplitude)`` segments."""
    chunks: list[numpy.ndarray] = []
    for seg_s, amp in segments:
        count = int(round(seg_s * rate))
        tick = numpy.arange(count, dtype=numpy.float64) / rate
        chunks.append(amp * numpy.cos(2.0 * math.pi * 440.0 * tick))
    pcm = (numpy.clip(numpy.concatenate(chunks), -1.0, 1.0) * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(pcm.tobytes())
    return buf.getvalue()


def _req(tmp_path: Path, inputs: dict[str, Any]) -> Any:
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    return types.SimpleNamespace(
        capability="acestep.bed",
        inputs=inputs,
        out_dir=out_dir,
        piece_dir=tmp_path,
        assets=[],
        depth="quick",
    )


def _filled_graph(runner: Any, caption: str) -> dict[str, Any]:
    """The submitted graph for ``caption`` through the real client fill."""
    flow = json.loads(FLOW_PATH.read_text(encoding="utf-8"))
    sent = runner._build_sent({"tier": "2b"})
    entry = runner._entry(caption, "bed", 30.0, sent)
    return comfyclient.fill(flow["graph"], comfyclient.values(flow, entry))


def test_the_graph_carries_the_fixed_lyrics_for_two_captions() -> None:
    runner = _load_runner()
    first = _filled_graph(runner, CAPTION_A)
    second = _filled_graph(runner, CAPTION_B)
    for graph, caption in ((first, CAPTION_A), (second, CAPTION_B)):
        encode = graph["encode"]["inputs"]
        assert encode["lyrics"] == FIXED_LYRICS
        assert encode["tags"] == caption
    assert first["encode"]["inputs"]["lyrics"] == second["encode"]["inputs"]["lyrics"]
    assert first["encode"]["inputs"]["tags"] != second["encode"]["inputs"]["tags"]


def test_the_graph_loads_the_four_pinned_model_files() -> None:
    runner = _load_runner()
    graph = _filled_graph(runner, CAPTION_A)
    found = sorted(
        value
        for body in graph.values()
        for key, value in body.get("inputs", {}).items()
        if isinstance(key, str)
        and (key.endswith("_name") or key.startswith("clip_name"))
        and key != "sampler_name"
    )
    assert found == sorted(MODEL_FILES)


def test_the_tiers_map_to_steps_and_cfg() -> None:
    runner = _load_runner()
    assert runner._build_sent({"tier": "2b"})["steps"] == STEPS_2B
    assert runner._build_sent({"tier": "2b"})["guidance"] == CFG_2B
    assert runner._build_sent({"tier": "xl"})["steps"] == STEPS_XL
    assert runner._build_sent({"tier": "xl"})["guidance"] == CFG_XL
    sent = runner._build_sent({"seed": 3, "steps": EXPLICIT_STEPS, "guidance": EXPLICIT_GUIDANCE})
    assert sent["steps"] == EXPLICIT_STEPS


def test_silence_detection_counts_interior_and_ignores_trailing(tmp_path: Path) -> None:
    runner = _load_runner()
    mid = tmp_path / "mid.wav"
    mid.write_bytes(_wav_bytes([(2.0, 0.35), (2.0, 0.0), (2.0, 0.35)]))
    assert abs(runner._interior_silence_s(mid, PIECE_S) - INTERIOR_S) < SILENCE_TOLERANCE_S
    lead = tmp_path / "lead.wav"
    lead.write_bytes(_wav_bytes([(2.0, 0.0), (4.0, 0.35)]))
    assert abs(runner._interior_silence_s(lead, PIECE_S) - INTERIOR_S) < SILENCE_TOLERANCE_S
    trailing = tmp_path / "trailing.wav"
    trailing.write_bytes(_wav_bytes([(4.0, 0.35), (2.0, 0.0)]))
    assert runner._interior_silence_s(trailing, PIECE_S) == 0.0
    clean = tmp_path / "clean.wav"
    clean.write_bytes(_wav_bytes([(PIECE_S, 0.35)]))
    assert runner._interior_silence_s(clean, PIECE_S) == 0.0


def _setup(monkeypatch: pytest.MonkeyPatch, payloads: list[bytes]) -> tuple[Any, Any, list[int]]:
    runner = _load_runner()
    audio = _make_audio()
    seen: list[int] = []

    def fake_download(caption: str, duration: float, sent: dict[str, Any]) -> bytes:
        del caption, duration
        seen.append(int(sent["seed"]))
        assert payloads, "more attempts than stubbed payloads"
        return payloads.pop(0)

    monkeypatch.setattr(runner, "_audio", lambda: audio)
    monkeypatch.setattr(runner, "_download_asset", fake_download)
    return runner, audio, seen


def test_a_first_attempt_with_interior_silence_retries_with_seed_plus_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    runner, audio, seen = _setup(
        monkeypatch,
        [
            _wav_bytes([(2.0, 0.35), (2.0, 0.0), (2.0, 0.35)]),
            _wav_bytes([(PIECE_S, 0.35)]),
        ],
    )
    inputs = {"caption": CAPTION_A, "name": "retry", "duration": PIECE_S, "seed": FIRST_SEED}
    result = runner.run(_req(tmp_path, inputs))
    assert seen == [FIRST_SEED, FIRST_SEED + 1]
    asset = result["assets"][0]
    assert asset["params"]["seeds_tried"] == [FIRST_SEED, FIRST_SEED + 1]
    assert asset["params"]["seed"] == FIRST_SEED + 1
    assert asset["seed"] == FIRST_SEED + 1
    out = tmp_path / "out" / "retry.wav"
    assert out.is_file()
    kept, rate = audio.read_wav(out)
    assert abs(audio.duration_s(kept, rate) - PIECE_S) < DURATION_TOLERANCE_S
    assert runner._interior_silence_s(out, PIECE_S) == 0.0
    capsys.readouterr()


def test_four_silent_attempts_keep_the_last_audio_and_fail_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # No SystemExit: the run returns the last attempt's asset, so the record is
    # kept and the existing verification path reports it failed.
    runner, _audio, seen = _setup(
        monkeypatch, [_wav_bytes([(2.0, 0.35), (2.0, 0.0), (2.0, 0.35)])] * 4
    )
    inputs = {"caption": CAPTION_A, "name": "silent", "duration": PIECE_S, "seed": FIRST_SEED}
    result = runner.run(_req(tmp_path, inputs))
    assert seen == [FIRST_SEED, FIRST_SEED + 1, FIRST_SEED + 2, FIRST_SEED + 3]
    captured = capsys.readouterr()
    assert f"every attempt had interior silence (seeds {seen})" in captured.err
    out = tmp_path / "out" / "silent.wav"
    assert out.is_file()
    asset = result["assets"][0]
    assert asset["params"]["seeds_tried"] == seen
    assert asset["params"]["seed"] == seen[-1]
    assert asset["seed"] == seen[-1]
    request = _req(tmp_path, inputs)
    bad = runner.verify(types.SimpleNamespace(**{**request.__dict__, "assets": [out]}))
    assert bad["assets"][0]["passed"] is False
    assert bad["assets"][0]["metrics"]["interior_silence_s"] > 0.0


def test_a_clean_first_attempt_tries_one_seed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, _audio, seen = _setup(monkeypatch, [_wav_bytes([(PIECE_S, 0.35)])])
    inputs = {"caption": CAPTION_A, "name": "clean", "duration": PIECE_S, "seed": FIRST_SEED}
    result = runner.run(_req(tmp_path, inputs))
    assert seen == [FIRST_SEED]
    assert result["assets"][0]["params"]["seeds_tried"] == [FIRST_SEED]


def test_a_hot_peak_is_limited_and_a_quiet_bed_is_untouched() -> None:
    runner = _load_runner()
    audio = _make_audio()
    hot = 0.99 * numpy.ones(RATE_HZ)
    assert audio.peak_dbfs(hot) > runner.PEAK_CEILING_DBFS
    limited = runner._limit_peak(audio, hot)
    assert abs(audio.peak_dbfs(limited) + 1.0) < PEAK_TOLERANCE_DB
    quiet = 0.05 * numpy.ones(RATE_HZ)
    assert runner._limit_peak(audio, quiet) is quiet


def test_verify_reports_interior_silence_but_passes_a_clean_bed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _load_runner()
    audio = _make_audio()
    monkeypatch.setattr(runner, "_audio", lambda: audio)
    inputs = {"caption": CAPTION_A, "name": "v", "duration": PIECE_S}
    request = _req(tmp_path, inputs)
    silent = tmp_path / "out" / "v.wav"
    silent.write_bytes(_wav_bytes([(2.0, 0.35), (2.0, 0.0), (2.0, 0.35)]))
    bad = runner.verify(types.SimpleNamespace(**{**request.__dict__, "assets": [silent]}))
    assert bad["assets"][0]["passed"] is False
    assert bad["assets"][0]["metrics"]["interior_silence_s"] > 0.0
    clean = tmp_path / "out" / "w.wav"
    clean.write_bytes(_wav_bytes([(PIECE_S, 0.35)]))
    good = runner.verify(types.SimpleNamespace(**{**request.__dict__, "assets": [clean]}))
    assert good["assets"][0]["passed"] is True
    assert good["assets"][0]["thresholds"] == {
        "duration_tolerance_s": 1.0,
        "peak_dbfs_min": -40.0,
    }
