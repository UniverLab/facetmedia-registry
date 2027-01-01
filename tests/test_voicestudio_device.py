"""The verification listeners' device choice and the verify skip, in-process.

The runner is imported over a stub SDK and a stub ``faster_whisper`` whose
loads (device, compute type) and transcribes are recorded, plus the real
``suspect``/``textnorm`` folding so word error rates behave like the pull-time
copy. The free-VRAM reading is a monkeypatched stand-in; the stub loader
raises on CUDA only when a test arms it. No backend, no GPU, no download:
every CUDA path is a stand-in decision, every transcript is scripted.
"""

from __future__ import annotations

import ctypes
import importlib.util
import json
import sys
import tomllib
import wave
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "voicestudio"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))

#: The clip text and the canned hearing, so the word error rate is zero.
TEXT = "revisamos la hipótesis con cuidado"
RATE_HZ = 24_000
#: The pinned listener sizes plus the 1 GiB margin, in MiB: the bar to clear.
NEED_MB = (486_212_372 + 1_527_906_378 + 1024**3 + 1024 * 1024 - 1) // (1024 * 1024)
#: One small plus one medium transcribe per verify call.
TRANSCRIBES_PER_VERIFY = 2

STUB_SDK = """
class Request:
    pass


class Runner:
    def __init__(self):
        self._verbs = {}

    def verb(self, name):
        def register(function):
            self._verbs[name] = function
            return function

        return register

    def main(self):
        return 0
"""

#: A stub faster-whisper: every load and transcribe is recorded, transcripts
#: come from HEARD in call order, and CUDA loads raise only when armed.
STUB_WHISPER = """
LOADS = []
HEARD = []
TRANSCRIBES = []
RAISE_ON_CUDA = False
RAISE_ON_MEDIUM_CUDA = False


class _Segment:
    def __init__(self, text):
        self.text = text


class WhisperModel:
    def __init__(self, path, device="cpu", compute_type="int8"):
        LOADS.append({"path": str(path), "device": device, "compute_type": compute_type})
        if device == "cuda" and RAISE_ON_CUDA:
            raise RuntimeError("libcublas.so.12: cannot open shared object file")
        if device == "cuda" and RAISE_ON_MEDIUM_CUDA and str(path).endswith("medium"):
            raise RuntimeError("libcudnn.so.9: cannot open shared object file")

    def transcribe(self, path, language=None, beam_size=None, vad_filter=False):
        TRANSCRIBES.append({"path": str(path), "language": language})
        return [_Segment(HEARD.pop(0))], {"language": language}
"""


def _stub_dir(tmp_path: Path) -> Path:
    """The stub: SDK, a recording faster-whisper, and the real textnorm."""
    folder = tmp_path / "stub"
    folder.mkdir()
    (folder / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    (folder / "faster_whisper.py").write_text(STUB_WHISPER, encoding="utf-8")
    facet_lib = folder / "facet_lib"
    facet_lib.mkdir()
    (facet_lib / "__init__.py").write_text("", encoding="utf-8")
    (facet_lib / "textnorm.py").write_text(
        (ROOT / "lib" / "textnorm.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    return folder


def _import_runner(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """The runner module in-process, over the recording stub whisper.

    The no-op-main guard mirrors the other in-process harnesses: a previous
    suite may leave its own stub SDK cached under the shared module name.
    """
    stub_dir = _stub_dir(tmp_path)
    monkeypatch.setenv("STUB_SDK_NO_MAIN", "1")
    monkeypatch.syspath_prepend(str(stub_dir))
    for name in ("faster_whisper", "voicestudio_runner_device"):
        sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(
        "voicestudio_runner_device", PACKAGE / "runner.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["voicestudio_runner_device"] = module
    spec.loader.exec_module(module)
    return module


def _whisper_state() -> Any:
    """The stub whisper module, holding its recorded loads and transcripts."""
    if "faster_whisper" not in sys.modules:
        importlib.import_module("faster_whisper")
    return sys.modules["faster_whisper"]


def _write_wav(path: Path, frames: int) -> None:
    """One silent clip, sized to the text's expected duration."""
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(RATE_HZ)
        writer.writeframes(b"\x00\x00" * frames)


def _expected_frames() -> int:
    """The frame count that lands the clip inside its duration band."""
    return int(len(TEXT) / 15.5 * RATE_HZ)


def _fake_audio() -> Any:
    """The audio surface verify reads: silence, no dropout."""
    return SimpleNamespace(
        read_wav=lambda _path: ([0.0] * RATE_HZ, RATE_HZ),
        digital_dropout_ms=lambda _samples, _rate: 0.0,
    )


def _verify_request(tmp_path: Path, wav: Path) -> Any:
    """A verify request over one narradora clip and its WAV."""
    models = tmp_path / "models"
    (models / "small").mkdir(parents=True, exist_ok=True)
    (models / "medium").mkdir(parents=True, exist_ok=True)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    return SimpleNamespace(
        capability="voicestudio.speak",
        inputs={
            "voice": "narradora",
            "model": "voxcpm2",
            "language": "es",
            "clip": [{"name": "intro", "text": TEXT, "seed": 7}],
        },
        out_dir=out,
        piece_dir=out,
        assets=[wav],
        _models={
            "faster-whisper-small-verify": models / "small",
            "faster-whisper-medium-verify": models / "medium",
        },
        model_path=lambda model_id: {
            "faster-whisper-small-verify": models / "small",
            "faster-whisper-medium-verify": models / "medium",
        }[model_id],
    )


def test_the_listeners_run_on_the_gpu_in_float16_when_it_fits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Free VRAM above the bar: cuda/float16 loads once per model, no fallback line."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_free_vram_mb", lambda: NEED_MB)
    req = _verify_request(tmp_path, tmp_path / "intro.wav")
    small, medium, device = module._load_listeners(req)
    assert device == "cuda"
    assert small is not None and medium is not None
    assert capsys.readouterr().out == ""
    loads = _whisper_state().LOADS
    assert len(loads) == TRANSCRIBES_PER_VERIFY
    for load in loads:
        assert load["device"] == "cuda"
        assert load["compute_type"] == "float16"


def test_the_listeners_fall_back_to_cpu_with_a_line_when_vram_is_short(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """1 GiB free: cpu/int8 loads and one line saying why."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_free_vram_mb", lambda: 1024)
    req = _verify_request(tmp_path, tmp_path / "intro.wav")
    _small, _medium, device = module._load_listeners(req)
    assert device == "cpu"
    out = capsys.readouterr().out
    assert "VERIFY listeners on CPU:" in out
    assert "MiB" in out
    for load in _whisper_state().LOADS:
        assert load["device"] == "cpu"
        assert load["compute_type"] == "int8"


def test_the_listeners_fall_back_to_cpu_one_mib_below_the_bar(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """One MiB under the ceiling-rounded bar: cpu/int8 and the line."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_free_vram_mb", lambda: NEED_MB - 1)
    req = _verify_request(tmp_path, tmp_path / "intro.wav")
    _small, _medium, device = module._load_listeners(req)
    assert device == "cpu"
    assert "VERIFY listeners on CPU:" in capsys.readouterr().out
    for load in _whisper_state().LOADS:
        assert load["device"] == "cpu"
        assert load["compute_type"] == "int8"


def test_the_listeners_fall_back_to_cpu_when_the_gpu_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unreadable GPU counts as not fitting: cpu/int8 and the line."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_free_vram_mb", lambda: None)
    req = _verify_request(tmp_path, tmp_path / "intro.wav")
    _small, _medium, device = module._load_listeners(req)
    assert device == "cpu"
    assert "VERIFY listeners on CPU:" in capsys.readouterr().out
    for load in _whisper_state().LOADS:
        assert load["device"] == "cpu"
        assert load["compute_type"] == "int8"


def test_the_listeners_fall_back_to_cpu_when_cuda_fails_to_load(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Room to spare but broken CUDA libraries: the probe fails, cpu wins."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_free_vram_mb", lambda: NEED_MB)
    _whisper_state().RAISE_ON_CUDA = True
    req = _verify_request(tmp_path, tmp_path / "intro.wav")
    _small, _medium, device = module._load_listeners(req)
    assert device == "cpu"
    out = capsys.readouterr().out
    assert "VERIFY listeners on CPU:" in out
    assert "libcublas" in out
    attempted = [load["device"] for load in _whisper_state().LOADS]
    assert "cuda" in attempted
    assert attempted[-2:] == ["cpu", "cpu"]


def test_verify_reports_an_identical_second_call_as_already_verified(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The second verify of the same bytes transcribes nothing and says so."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_free_vram_mb", lambda: None)
    monkeypatch.setattr(module, "_audio", _fake_audio)
    monkeypatch.setenv("FACET_HOME", str(tmp_path / "home"))
    _whisper_state().HEARD.extend([TEXT, TEXT])
    wav = tmp_path / "intro.wav"
    _write_wav(wav, _expected_frames())
    first = module.verify(_verify_request(tmp_path, wav))["assets"][0]
    assert first["passed"] is True
    assert first["metrics"]["device"] == "cpu"
    assert "already_verified" not in first
    assert len(_whisper_state().TRANSCRIBES) == TRANSCRIBES_PER_VERIFY
    second = module.verify(_verify_request(tmp_path, wav))["assets"][0]
    assert second["already_verified"] is True
    assert second["metrics"] == first["metrics"]
    assert len(_whisper_state().TRANSCRIBES) == TRANSCRIBES_PER_VERIFY


def test_verify_retranscribes_when_the_file_bytes_change(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A changed file hashes differently: it transcribes again, no flag."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_free_vram_mb", lambda: None)
    monkeypatch.setattr(module, "_audio", _fake_audio)
    monkeypatch.setenv("FACET_HOME", str(tmp_path / "home"))
    _whisper_state().HEARD.extend([TEXT, TEXT])
    wav = tmp_path / "intro.wav"
    _write_wav(wav, _expected_frames())
    module.verify(_verify_request(tmp_path, wav))
    assert len(_whisper_state().TRANSCRIBES) == TRANSCRIBES_PER_VERIFY
    _write_wav(wav, _expected_frames() + RATE_HZ // 10)
    _whisper_state().HEARD.extend([TEXT, TEXT])
    entry = module.verify(_verify_request(tmp_path, wav))["assets"][0]
    assert entry["passed"] is True
    assert "already_verified" not in entry
    assert len(_whisper_state().TRANSCRIBES) == 2 * TRANSCRIBES_PER_VERIFY


def test_verify_records_the_gpu_device_in_its_metrics(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """On a fitting card the receipt names cuda and the loads are float16."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_free_vram_mb", lambda: NEED_MB)
    monkeypatch.setattr(module, "_audio", _fake_audio)
    monkeypatch.setenv("FACET_HOME", str(tmp_path / "home"))
    _whisper_state().HEARD.extend([TEXT, TEXT])
    wav = tmp_path / "intro.wav"
    _write_wav(wav, _expected_frames())
    entry = module.verify(_verify_request(tmp_path, wav))["assets"][0]
    assert entry["passed"] is True
    assert entry["metrics"]["device"] == "cuda"
    assert "already_verified" not in entry
    for load in _whisper_state().LOADS:
        assert load["device"] == "cuda"
        assert load["compute_type"] == "float16"


def test_the_manifest_holds_the_engine_for_thirty_minutes() -> None:
    """The sidecar idle timeout outlasts a batch: 1800 s, as a string."""
    env = MANIFEST["engine"]["server"]["env"]
    assert env["OMNIVOICE_SIDECAR_IDLE_TIMEOUT_S"] == "1800"
    assert MANIFEST["version"] == "0.4.2"


def test_the_listeners_fall_back_to_cpu_when_medium_cuda_fails_to_load(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Small loads on CUDA but medium fails: cpu/int8 wins and prints why."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_free_vram_mb", lambda: NEED_MB)
    _whisper_state().RAISE_ON_MEDIUM_CUDA = True
    req = _verify_request(tmp_path, tmp_path / "intro.wav")
    _small, _medium, device = module._load_listeners(req)
    assert device == "cpu"
    out = capsys.readouterr().out
    assert "VERIFY listeners on CPU:" in out
    assert "libcudnn" in out
    attempted = [load["device"] for load in _whisper_state().LOADS]
    assert attempted == ["cuda", "cuda", "cpu", "cpu"]


def test_verify_skips_loading_listeners_when_all_assets_are_cached(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A full cache hit never loads whisper or reads VRAM."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_free_vram_mb", lambda: None)
    monkeypatch.setattr(module, "_audio", _fake_audio)
    monkeypatch.setenv("FACET_HOME", str(tmp_path / "home"))
    _whisper_state().HEARD.extend([TEXT, TEXT])
    wav = tmp_path / "intro.wav"
    _write_wav(wav, _expected_frames())
    first = module.verify(_verify_request(tmp_path, wav))["assets"][0]
    assert first["passed"] is True

    def _unexpected_load(_req: Any) -> Any:
        raise AssertionError("verify should not load listeners when all assets are cached")

    monkeypatch.setattr(module, "_load_listeners", _unexpected_load)
    second = module.verify(_verify_request(tmp_path, wav))["assets"][0]
    assert second["already_verified"] is True
    assert second["metrics"] == first["metrics"]


def test_verify_skips_cached_asset_and_transcribes_only_new_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Mixed batch: cached clip returns stored metrics, new clip loads once."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_free_vram_mb", lambda: NEED_MB)
    monkeypatch.setattr(module, "_audio", _fake_audio)
    monkeypatch.setenv("FACET_HOME", str(tmp_path / "home"))
    wav_one = tmp_path / "intro.wav"
    wav_two = tmp_path / "outro.wav"
    _write_wav(wav_one, _expected_frames())
    _write_wav(wav_two, _expected_frames() + RATE_HZ // 10)
    _whisper_state().HEARD.extend([TEXT, TEXT])
    first = module.verify(_verify_request(tmp_path, wav_one))["assets"][0]
    assert first["passed"] is True

    req = _verify_request(tmp_path, wav_one)
    req.inputs["clip"].append({"name": "outro", "text": TEXT, "seed": 8})
    req.assets = [wav_one, wav_two]
    _whisper_state().LOADS.clear()
    _whisper_state().TRANSCRIBES.clear()
    _whisper_state().HEARD.extend([TEXT, TEXT])
    results = module.verify(req)["assets"]
    assert results[0]["already_verified"] is True
    assert "already_verified" not in results[1]
    assert len(_whisper_state().LOADS) == TRANSCRIBES_PER_VERIFY
    assert len(_whisper_state().TRANSCRIBES) == TRANSCRIBES_PER_VERIFY


def test_verify_retranscribes_on_verifier_mismatch_and_ignores_missing_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A record from another verifier is ignored; missing files never raise."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_free_vram_mb", lambda: None)
    monkeypatch.setattr(module, "_audio", _fake_audio)
    monkeypatch.setenv("FACET_HOME", str(tmp_path / "home"))
    assert module.clipcache.verify_cached(tmp_path / "missing.wav", module.VERIFIER) is None
    wav = tmp_path / "intro.wav"
    _write_wav(wav, _expected_frames())
    cache_path = module.clipcache.verify_cache_path()
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    digest = module.clipcache.verify_key(wav)
    cache_path.write_text(
        json.dumps({digest: {"verifier": "old-verifier", "passed": True, "metrics": {}}}),
        encoding="utf-8",
    )
    _whisper_state().HEARD.extend([TEXT, TEXT])
    entry = module.verify(_verify_request(tmp_path, wav))["assets"][0]
    assert entry["passed"] is True
    assert "already_verified" not in entry
    assert len(_whisper_state().TRANSCRIBES) == TRANSCRIBES_PER_VERIFY


def test_preload_cuda_libs_loads_nvidia_wheels_globally(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """CUDA runtime wheels in site-packages are loaded with RTLD_GLOBAL."""
    module = _import_runner(monkeypatch, tmp_path)
    nvidia_dir = tmp_path / "nvidia"
    cublas_lib = nvidia_dir / "cublas" / "lib"
    cudnn_lib = nvidia_dir / "cudnn" / "lib"
    cublas_lib.mkdir(parents=True)
    cudnn_lib.mkdir(parents=True)
    so_cublas = cublas_lib / "libcublas.so.12"
    so_cudnn = cudnn_lib / "libcudnn.so.9"
    so_cublas.write_bytes(b"")
    so_cudnn.write_bytes(b"")
    monkeypatch.setitem(sys.modules, "nvidia", SimpleNamespace(__path__=[str(nvidia_dir)]))
    loaded: list[tuple[str, int]] = []

    def _fake_cdll(path: str, mode: int = 0) -> None:
        loaded.append((path, mode))

    monkeypatch.setattr(module.ctypes, "CDLL", _fake_cdll)
    module._preload_cuda_libs()
    assert loaded == [
        (str(so_cublas), ctypes.RTLD_GLOBAL),
        (str(so_cudnn), ctypes.RTLD_GLOBAL),
    ]


def test_run_records_device_and_populates_verify_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A passing run records properties.device and lets verify skip re-transcribing."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_free_vram_mb", lambda: NEED_MB)
    monkeypatch.setattr(module, "_audio", _fake_audio)
    monkeypatch.setattr(module, "_base_url", lambda: "http://127.0.0.1:1")
    monkeypatch.setattr(
        module,
        "preflight",
        SimpleNamespace(_wait_ready=lambda _u: None, forward_licenses=lambda _u, _m: None),
    )
    monkeypatch.setattr(module, "_check_speak_voice", lambda _u, _v: None)
    monkeypatch.setattr(module, "_engines", lambda: SimpleNamespace(SIDECAR_ENGINES=()))
    monkeypatch.setenv("FACET_HOME", str(tmp_path / "home"))
    wav_src = tmp_path / "src.wav"
    _write_wav(wav_src, _expected_frames())
    wav_bytes = wav_src.read_bytes()
    monkeypatch.setattr(module, "_post_speak", lambda _u, _n, _b: wav_bytes)
    _whisper_state().HEARD.extend([TEXT, TEXT])
    req = _verify_request(tmp_path, tmp_path / "out" / "intro.wav")
    result = module.run(req)
    asset = result["assets"][0]
    assert asset["properties"]["device"] == "cuda"
    req.assets = [req.out_dir / asset["file"]]

    def _unexpected_load(_req: Any) -> Any:
        raise AssertionError("verify after a passing run should not reload listeners")

    monkeypatch.setattr(module, "_load_listeners", _unexpected_load)
    verdict = module.verify(req)["assets"][0]
    assert verdict["already_verified"] is True
    assert verdict["metrics"]["device"] == "cuda"
