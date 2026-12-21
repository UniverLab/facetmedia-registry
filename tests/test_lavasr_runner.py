"""The lavasr run/verify/preview/doctor cycle with stubbed LavaSR and torch."""

from __future__ import annotations

import json
import math
import os
import struct
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "lavasr"
RUNNER = PACKAGE / "runner.py"
AUDIO_SCHEMA = json.loads((ROOT / "schemas" / "preview" / "audio.schema.json").read_text())
GENERIC_SCHEMA = json.loads((ROOT / "schemas" / "preview" / "generic.schema.json").read_text())
MODEL_ID = "lavasr-v2"
RATE = 48000
LOW_RATE = 8000
MID_RATE = 16000
DURATION_S = 1.0
DURATION_TOL_S = 0.15
WAVEFORM_BINS = 1200
SUMMARY_MAX = 160
EXPECTED_ASSETS = 2
STEREO_CHANNELS = 2

STUB_SDK = """
import json
import sys
from pathlib import Path


class Request:
    def __init__(self, data):
        self.verb = str(data.get("verb", ""))
        self.capability = str(data.get("capability", ""))
        self.depth = str(data.get("depth", "quick"))
        self.inputs = dict(data.get("inputs") or {})
        self.out_dir = Path(str(data.get("out_dir", "")))
        self.piece_dir = Path(str(data.get("piece_dir", "")))
        self.assets = [Path(str(item)) for item in data.get("assets") or []]
        self._models = {str(k): Path(str(v)) for k, v in (data.get("models") or {}).items()}

    @classmethod
    def from_file(cls, path):
        return cls(json.loads(Path(path).read_text()))

    def model_path(self, model_id):
        return self._models[model_id]


class Runner:
    def __init__(self):
        self._verbs = {}

    def verb(self, name):
        def register(function):
            self._verbs[name] = function
            return function

        return register

    def run(self, argv):
        verb, *rest = argv
        values = {rest[index]: rest[index + 1] for index in range(0, len(rest), 2)}
        result = self._verbs[verb](Request.from_file(values["--input"]))
        Path(values["--result"]).write_text(json.dumps(result))
        return 0

    def main(self):
        raise SystemExit(self.run(sys.argv[1:]))
"""

STUB_AUDIOPREVIEW = """
import math
import struct
import wave
import numpy as np

WAVEFORM_BINS = 1200


def read_wav(path):
    try:
        w = wave.open(str(path), "rb")
    except wave.Error as exc:
        raise RuntimeError(f"cannot open {path}: {exc}") from exc
    with w:
        ch = w.getnchannels()
        rate = w.getframerate()
        frames = w.readframes(w.getnframes())
    vals = struct.unpack(f"<{len(frames) // 2}h", frames) if frames else ()
    arr = np.asarray(vals, dtype=np.float64) / 32768.0
    if ch > 1:
        arr = arr.reshape(-1, ch)
    return arr, int(rate)


def write_wav(path, samples, rate):
    arr = np.clip(np.asarray(samples, dtype=np.float64), -1.0, 1.0)
    if arr.ndim == 1:
        ch = 1
        flat = arr
    else:
        ch = int(arr.shape[1])
        flat = arr.reshape(-1)
    pcm = np.rint(flat * 32767.0).astype("<i2").tobytes()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(int(rate))
        w.writeframes(pcm)


def duration_s(samples, rate):
    return len(samples) / rate if rate else 0.0


def channels(samples):
    return 1 if samples.ndim == 1 else int(samples.shape[1])


def peak_dbfs(samples):
    peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
    return -160.0 if peak <= 0.0 else max(20.0 * math.log10(peak), -160.0)


def integrated_lufs(samples, rate):
    if len(samples) == 0:
        return -80.0
    rms = float(np.sqrt(np.mean(np.square(samples))))
    if rms <= 1e-6:
        return -80.0
    return max(20.0 * math.log10(rms) - 0.691, -69.0)


def waveform(samples):
    mono = samples if samples.ndim == 1 else samples.mean(axis=1)
    count = len(mono)
    if count == 0:
        return {"bins": WAVEFORM_BINS, "min": [0.0] * WAVEFORM_BINS, "max": [0.0] * WAVEFORM_BINS}
    mins, maxs = [], []
    for i in range(WAVEFORM_BINS):
        s = i * count // WAVEFORM_BINS
        e = max((i + 1) * count // WAVEFORM_BINS, s + 1)
        chunk = mono[count - 1 : count] if s >= count else mono[s:e]
        mins.append(round(float(np.min(chunk)), 6))
        maxs.append(round(float(np.max(chunk)), 6))
    return {"bins": WAVEFORM_BINS, "min": mins, "max": maxs}


def momentary(samples, rate):
    val = integrated_lufs(samples, rate)
    return [None if val <= -70.0 else round(val, 2)]


def silences(samples, rate):
    return []


def clipped_samples(samples):
    return int(np.count_nonzero(np.abs(samples) >= 0.988))
"""

STUB_TORCH = """
import numpy as np

__version__ = "2.13.0-stub"
float32 = np.float32


class _FakeTensor:
    def __init__(self, data):
        self._data = np.asarray(data, dtype=np.float32)

    @property
    def ndim(self):
        return self._data.ndim

    @property
    def shape(self):
        return self._data.shape

    def unsqueeze(self, dim):
        return _FakeTensor(np.expand_dims(self._data, axis=dim))

    def detach(self):
        return self

    def cpu(self):
        return self

    def numpy(self):
        return self._data

    def reshape(self, *shape):
        return _FakeTensor(self._data.reshape(*shape))


def tensor(data, dtype=None):
    return _FakeTensor(data)


def log(x):
    return np.log(x)


def clip(x, min=None, max=None):
    return np.clip(x, min, max)


class _NN:
    class Module:
        def __init__(self):
            pass


nn = _NN()
"""

STUB_TORCHAUDIO = """
import numpy as np
import torch

__version__ = "2.11.1-stub"


class _Functional:
    @staticmethod
    def resample(wav, orig_freq, new_freq):
        arr = wav.numpy() if hasattr(wav, "numpy") else np.asarray(wav, dtype=np.float32)
        if orig_freq == new_freq:
            return torch.tensor(arr)
        n_out = max(1, round(len(arr) * new_freq / orig_freq))
        xs_old = np.linspace(0.0, 1.0, len(arr), endpoint=False)
        xs_new = np.linspace(0.0, 1.0, n_out, endpoint=False)
        out = np.interp(xs_new, xs_old, arr).astype(np.float32)
        return torch.tensor(out)


class _Transforms:
    class MelSpectrogram:
        def __init__(self, **kwargs):
            self.kwargs = kwargs


functional = _Functional()
transforms = _Transforms()
"""

STUB_VOCOS_FE = """
import inspect


def safe_log(x, clip_val=1e-7):
    return x


class MelSpectrogramFeatures:
    def __init__(self, sample_rate=24000, n_fft=1024, hop_length=256, n_mels=100, padding="center"):
        self.sample_rate = sample_rate
"""

STUB_LAVASR_MODEL = """
import inspect
import json
import os
import numpy as np
import torch
import vocos.feature_extractors as fe


class _FakeBWE:
    def __init__(self):
        self.lr_refiner = None


class LavaEnhance2:
    def __init__(self, model_dir, device="cpu"):
        self.model_dir = str(model_dir)
        self.device = device
        self.bwe_model = _FakeBWE()
        self.calls = []
        safe_default = inspect.signature(fe.safe_log).parameters["clip_val"].default
        extractor = fe.MelSpectrogramFeatures(
            sample_rate=48000,
            n_fft=1024,
            hop_length=256,
            n_mels=80,
            padding="center",
            f_min=20,
            f_max=16000,
            norm="slaney",
            mel_scale="slaney",
        )
        kw = extractor.mel_spec.kwargs
        self._shim_ok = (
            kw.get("f_min") == 20
            and kw.get("f_max") == 16000
            and kw.get("norm") == "slaney"
            and kw.get("mel_scale") == "slaney"
            and safe_default == 1e-5
        )

    def _record(self, entry):
        log_path = os.environ.get("STUB_LAVASR_LOG")
        if log_path:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\\n")

    def enhance(self, wav, enhance=True, denoise=True, batch=False):
        arr = wav.numpy().reshape(-1)
        ref = self.bwe_model.lr_refiner
        self._record({
            "model_dir": self.model_dir,
            "device": self.device,
            "enhance": enhance,
            "denoise": denoise,
            "batch": batch,
            "in_shape": list(wav.shape),
            "refiner": None if ref is None else {
                "device": ref.device,
                "cutoff": ref.cutoff,
                "transition_bins": ref.transition_bins,
            },
            "shim_ok": self._shim_ok,
        })
        n_out = len(arr) * 3
        if batch:
            n_out += 9600  # mimic 1.28 s batch padding
        xs_old = np.linspace(0.0, 1.0, len(arr), endpoint=False)
        xs_new = np.linspace(0.0, 1.0, n_out, endpoint=False)
        out = np.interp(xs_new, xs_old, arr).astype(np.float32)
        return torch.tensor(out)
"""

STUB_MERGE = """
class FastLRMerge:
    def __init__(self, sample_rate=48000, cutoff=4000, transition_bins=256, device="cpu"):
        self.sample_rate = sample_rate
        self.cutoff = cutoff
        self.transition_bins = transition_bins
        self.device = device
"""


def _write_tone(path: Path, rate: int, channels: int = 1, seconds: float = DURATION_S) -> None:
    count = int(rate * seconds)
    frames = bytearray()
    for i in range(count):
        val = round(0.45 * math.sin(2 * math.pi * 440.0 * i / rate) * 32767)
        for ch in range(channels):
            sample = val if ch == 0 else round(val * 0.8)
            frames.extend(struct.pack("<h", sample))
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(bytes(frames))


def _write_silence(path: Path, rate: int, channels: int = 1, seconds: float = DURATION_S) -> None:
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(b"\x00\x00" * (int(rate * seconds) * channels))


def _prepare_env(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    stub = tmp_path / "stub"
    stub.mkdir()
    (stub / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    (stub / "torch.py").write_text(STUB_TORCH, encoding="utf-8")
    (stub / "torchaudio.py").write_text(STUB_TORCHAUDIO, encoding="utf-8")
    for mod, ver in (
        ("librosa", "1.0.1"),
        ("soundfile", "0.14.0"),
        ("pyloudnorm", "0.2.0"),
        ("huggingface_hub", "2.8.0"),
    ):
        (stub / f"{mod}.py").write_text(f'__version__ = "{ver}"\n', encoding="utf-8")
    vocos = stub / "vocos"
    vocos.mkdir()
    (vocos / "__init__.py").write_text('__version__ = "0.1.0"\n', encoding="utf-8")
    (vocos / "feature_extractors.py").write_text(STUB_VOCOS_FE, encoding="utf-8")
    (vocos / "modules.py").write_text("def safe_log(x, clip_val=1e-7):\n    return x\n")
    facet_lib = stub / "facet_lib"
    facet_lib.mkdir()
    (facet_lib / "__init__.py").write_text("", encoding="utf-8")
    (facet_lib / "audiopreview.py").write_text(STUB_AUDIOPREVIEW, encoding="utf-8")

    src = tmp_path / "src"
    lavasr = src / "LavaSR"
    (lavasr / "enhancer").mkdir(parents=True)
    (lavasr / "__init__.py").write_text("", encoding="utf-8")
    (lavasr / "model.py").write_text(STUB_LAVASR_MODEL, encoding="utf-8")
    (lavasr / "enhancer" / "__init__.py").write_text("", encoding="utf-8")
    (lavasr / "enhancer" / "linkwitz_merge.py").write_text(STUB_MERGE, encoding="utf-8")

    model = tmp_path / "model"
    (model / "enhancer_v2").mkdir(parents=True)
    (model / "denoiser").mkdir(parents=True)
    (model / "denoiser" / "denoiser.bin").write_bytes(b"stub")

    out = tmp_path / "out"
    out.mkdir()
    return stub, src, model, out


def _base_request(
    out: Path, model: Path, audio: Path, name: str, **extra: object
) -> dict[str, object]:
    return {
        "protocol": 1,
        "verb": "run",
        "capability": "lavasr.restore",
        "depth": "quick",
        "inputs": {"audio": str(audio), "name": name, **extra},
        "out_dir": str(out),
        "piece_dir": str(out),
        "models": {MODEL_ID: str(model)},
        "assets": [],
    }


def _call(
    tmp_path: Path,
    stub: Path,
    src: Path,
    request: dict[str, object],
    tag: str,
    extra_env: dict[str, str] | None = None,
    expect_ok: bool = True,
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
    req_path = tmp_path / f"{tag}-req.json"
    res_path = tmp_path / f"{tag}-res.json"
    req_path.write_text(json.dumps(request), encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(stub), "FACET_SOURCE_DIR": str(src)}
    if extra_env:
        env.update(extra_env)
    done = subprocess.run(
        [
            sys.executable,
            str(RUNNER),
            str(request["verb"]),
            "--input",
            str(req_path),
            "--result",
            str(res_path),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if expect_ok:
        assert done.returncode == 0, done.stdout + done.stderr
        return done, json.loads(res_path.read_text(encoding="utf-8"))
    return done, {}


def _read_calls(log: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line]


def test_run_mono_writes_48k_wav_and_receipt_with_vocos_shim(tmp_path: Path) -> None:
    stub, src, model, out = _prepare_env(tmp_path)
    source = tmp_path / "low.wav"
    _write_tone(source, LOW_RATE, channels=1)
    log = tmp_path / "calls.jsonl"
    _done, result = _call(
        tmp_path,
        stub,
        src,
        _base_request(out, model, source, "take-restored"),
        "run-mono",
        {"STUB_LAVASR_LOG": str(log)},
    )
    assets = result["assets"]
    assert len(assets) == EXPECTED_ASSETS
    wav_asset, receipt_asset = assets
    assert wav_asset["file"] == "take-restored.wav"
    assert wav_asset["kind"] == "audio"
    assert wav_asset["properties"]["sample_rate_hz"] == RATE
    assert wav_asset["properties"]["channels"] == 1
    assert abs(wav_asset["properties"]["duration_s"] - DURATION_S) <= DURATION_TOL_S
    assert receipt_asset["file"] == "take-restored.receipt.json"
    assert receipt_asset["kind"] == "text"
    receipt = json.loads((out / "take-restored.receipt.json").read_text(encoding="utf-8"))
    assert receipt["device"] == "cpu"
    assert receipt["src_ch"] == 1
    assert receipt["sr"] == RATE
    assert receipt["denoise"] is True
    assert receipt["stages"] == ["decode", "denoise", "enhance_48k"]
    assert receipt["licenses"] == ["Apache-2.0", "MIT"]
    (call,) = _read_calls(log)
    assert call["device"] == "cpu"
    assert call["denoise"] is True
    assert call["batch"] is False
    assert call["in_shape"][0] == 1
    assert call["refiner"] == {"device": "cpu", "cutoff": 4000, "transition_bins": 1024}
    assert call["shim_ok"] is True


def test_run_stereo_preserves_channels(tmp_path: Path) -> None:
    stub, src, model, out = _prepare_env(tmp_path)
    source = tmp_path / "stereo.wav"
    _write_tone(source, MID_RATE, channels=2)
    log = tmp_path / "calls.jsonl"
    _done, result = _call(
        tmp_path,
        stub,
        src,
        _base_request(out, model, source, "stereo-out"),
        "run-stereo",
        {"STUB_LAVASR_LOG": str(log)},
    )
    assert result["assets"][0]["properties"]["channels"] == STEREO_CHANNELS
    assert result["assets"][0]["properties"]["sample_rate_hz"] == RATE
    receipt = json.loads((out / "stereo-out.receipt.json").read_text(encoding="utf-8"))
    assert receipt["src_ch"] == STEREO_CHANNELS
    assert receipt["input_sr"] == MID_RATE
    calls = _read_calls(log)
    assert len(calls) == STEREO_CHANNELS
    assert calls[0]["refiner"]["cutoff"] == MID_RATE // 2


def test_run_denoise_false_and_batch_trims_padding(tmp_path: Path) -> None:
    stub, src, model, out = _prepare_env(tmp_path)
    source = tmp_path / "low.wav"
    _write_tone(source, LOW_RATE, channels=1)
    log = tmp_path / "calls.jsonl"
    _done, result = _call(
        tmp_path,
        stub,
        src,
        _base_request(
            out,
            model,
            source,
            "batch-out",
            **{"input-sr": MID_RATE, "denoise": False, "batch": True},
        ),
        "run-batch",
        {"STUB_LAVASR_LOG": str(log)},
    )
    assert abs(result["assets"][0]["properties"]["duration_s"] - DURATION_S) <= DURATION_TOL_S
    receipt = json.loads((out / "batch-out.receipt.json").read_text(encoding="utf-8"))
    assert receipt["denoise"] is False
    assert receipt["stages"] == ["decode", "enhance_48k"]
    (call,) = _read_calls(log)
    assert call["denoise"] is False
    assert call["batch"] is True
    assert call["refiner"]["cutoff"] == MID_RATE // 2


def test_run_rejects_input_sr_outside_8000_to_48000(tmp_path: Path) -> None:
    stub, src, model, out = _prepare_env(tmp_path)
    source = tmp_path / "low.wav"
    _write_tone(source, LOW_RATE, channels=1)
    for bad_sr in (7999, 48001):
        done, _ = _call(
            tmp_path,
            stub,
            src,
            _base_request(out, model, source, "bad-sr", **{"input-sr": bad_sr}),
            f"run-bad-sr-{bad_sr}",
            expect_ok=False,
        )
        assert done.returncode != 0
        assert "input-sr" in (done.stderr + done.stdout)


def test_run_fails_without_model_files_or_source_dir(tmp_path: Path) -> None:
    stub, src, _model, out = _prepare_env(tmp_path)
    source = tmp_path / "low.wav"
    _write_tone(source, LOW_RATE)
    bad_model = tmp_path / "empty-model"
    bad_model.mkdir()
    done, _ = _call(
        tmp_path,
        stub,
        src,
        _base_request(out, bad_model, source, "missing-model"),
        "fail-model",
        expect_ok=False,
    )
    assert done.returncode != 0
    assert "enhancer_v2" in (done.stderr + done.stdout)

    good_model = tmp_path / "model"
    done_src, _ = _call(
        tmp_path,
        stub,
        tmp_path / "missing-src",
        _base_request(out, good_model, source, "missing-src"),
        "fail-src",
        expect_ok=False,
    )
    assert done_src.returncode != 0
    assert "LavaSR checkout" in (done_src.stderr + done_src.stdout)


def _setup_verified_clip(
    tmp_path: Path,
) -> tuple[Path, Path, Path, Path, dict[str, object], Path, Path]:
    stub, src, model, out = _prepare_env(tmp_path)
    source = tmp_path / "stereo.wav"
    _write_tone(source, LOW_RATE, channels=STEREO_CHANNELS)
    req = _base_request(out, model, source, "clip")
    _call(tmp_path, stub, src, req, "v-run")
    return stub, src, model, out, req, out / "clip.wav", out / "clip.receipt.json"


def test_verify_passes_and_rejects_bad_receipts(tmp_path: Path) -> None:
    stub, src, _model, _out, req, wav_path, receipt_path = _setup_verified_clip(tmp_path)

    _d, ok = _call(
        tmp_path,
        stub,
        src,
        {**req, "verb": "verify", "assets": [str(wav_path), str(receipt_path)]},
        "v-ok",
    )
    assert all(entry["passed"] is True for entry in ok["assets"])
    assert ok["assets"][0]["verifier"] == "lavasr-v2@b98dc8be"

    receipt_saved = receipt_path.read_text(encoding="utf-8")
    receipt_path.unlink()
    _d, no_rec = _call(
        tmp_path,
        stub,
        src,
        {**req, "verb": "verify", "assets": [str(wav_path)]},
        "v-norec",
    )
    assert no_rec["assets"][0]["passed"] is False
    assert "receipt file is missing" in no_rec["assets"][0]["metrics"]["error"]

    bad = json.loads(receipt_saved)
    bad["stages"] = ["decode", "enhance_48k"]
    receipt_path.write_text(json.dumps(bad), encoding="utf-8")
    _d, no_dn = _call(
        tmp_path,
        stub,
        src,
        {**req, "verb": "verify", "assets": [str(wav_path), str(receipt_path)]},
        "v-nodn",
    )
    assert no_dn["assets"][0]["passed"] is False
    assert "denoise stage" in no_dn["assets"][0]["metrics"]["error"]

    bad_lic = json.loads(receipt_saved)
    bad_lic["licenses"] = ["Apache-2.0"]
    receipt_path.write_text(json.dumps(bad_lic), encoding="utf-8")
    _d, no_lic = _call(
        tmp_path,
        stub,
        src,
        {**req, "verb": "verify", "assets": [str(wav_path), str(receipt_path)]},
        "v-nolic",
    )
    assert no_lic["assets"][0]["passed"] is False
    assert "MIT" in no_lic["assets"][0]["metrics"]["error"]
    assert no_lic["assets"][1]["passed"] is False
    assert "MIT" in no_lic["assets"][1]["metrics"]["error"]

    bad_dev = json.loads(receipt_saved)
    bad_dev["device"] = "cuda"
    receipt_path.write_text(json.dumps(bad_dev), encoding="utf-8")
    _d, dev_res = _call(
        tmp_path,
        stub,
        src,
        {**req, "verb": "verify", "assets": [str(wav_path), str(receipt_path)]},
        "v-dev",
    )
    assert dev_res["assets"][0]["passed"] is False
    assert "not 'cpu'" in dev_res["assets"][0]["metrics"]["error"]

    bad_sr = json.loads(receipt_saved)
    bad_sr["sr"] = MID_RATE
    receipt_path.write_text(json.dumps(bad_sr), encoding="utf-8")
    _d, sr_res = _call(
        tmp_path,
        stub,
        src,
        {**req, "verb": "verify", "assets": [str(wav_path), str(receipt_path)]},
        "v-sr",
    )
    assert sr_res["assets"][0]["passed"] is False
    assert "not 48000" in sr_res["assets"][0]["metrics"]["error"]


def test_verify_denoise_false_and_no_cross_asset_receipt(tmp_path: Path) -> None:
    stub, src, _model, out, req, wav_path, receipt_path = _setup_verified_clip(tmp_path)
    orig = json.loads(receipt_path.read_text(encoding="utf-8"))
    base_inputs = req["inputs"]
    assert isinstance(base_inputs, dict)
    no_dn_inputs: dict[str, object] = {**base_inputs, "denoise": False}

    # Matching denoise=false receipt without denoise stage passes.
    no_dn = {**orig, "denoise": False, "stages": ["decode", "enhance_48k"]}
    receipt_path.write_text(json.dumps(no_dn), encoding="utf-8")
    _d, ok_res = _call(
        tmp_path,
        stub,
        src,
        {
            **req,
            "verb": "verify",
            "inputs": no_dn_inputs,
            "assets": [str(wav_path), str(receipt_path)],
        },
        "v-dn-false-ok",
    )
    assert all(entry["passed"] is True for entry in ok_res["assets"])

    # Unexpected denoise stage when denoise=false is rejected.
    bad_dn = {**orig, "denoise": False, "stages": ["decode", "denoise", "enhance_48k"]}
    receipt_path.write_text(json.dumps(bad_dn), encoding="utf-8")
    _d, bad_res = _call(
        tmp_path,
        stub,
        src,
        {
            **req,
            "verb": "verify",
            "inputs": no_dn_inputs,
            "assets": [str(wav_path), str(receipt_path)],
        },
        "v-dn-false-bad",
    )
    assert bad_res["assets"][0]["passed"] is False
    assert "unexpectedly contains denoise stage" in bad_res["assets"][0]["metrics"]["error"]

    # Missing matching receipt must not borrow another asset's receipt.
    other_receipt = out / "other.receipt.json"
    other_receipt.write_text(json.dumps(orig), encoding="utf-8")
    receipt_path.unlink()
    _d, cross = _call(
        tmp_path,
        stub,
        src,
        {**req, "verb": "verify", "assets": [str(wav_path), str(other_receipt)]},
        "v-cross",
    )
    assert cross["assets"][0]["passed"] is False
    assert "receipt file is missing" in cross["assets"][0]["metrics"]["error"]
    assert cross["assets"][1]["passed"] is True


def test_verify_rejects_bad_wav_properties(tmp_path: Path) -> None:
    stub, src, _model, _out, req, wav_path, _receipt_path = _setup_verified_clip(tmp_path)

    _write_tone(wav_path, MID_RATE, channels=STEREO_CHANNELS)
    _d, bad_rate = _call(
        tmp_path,
        stub,
        src,
        {**req, "verb": "verify", "assets": [str(wav_path)]},
        "v-rate",
    )
    assert bad_rate["assets"][0]["passed"] is False
    assert "not 48000" in bad_rate["assets"][0]["metrics"]["error"]

    _write_tone(wav_path, RATE, channels=1)
    _d, bad_ch = _call(
        tmp_path,
        stub,
        src,
        {**req, "verb": "verify", "assets": [str(wav_path)]},
        "v-ch",
    )
    assert bad_ch["assets"][0]["passed"] is False
    assert "channels" in bad_ch["assets"][0]["metrics"]["error"]

    _write_tone(wav_path, RATE, channels=STEREO_CHANNELS, seconds=0.4)
    _d, bad_dur = _call(
        tmp_path,
        stub,
        src,
        {**req, "verb": "verify", "assets": [str(wav_path)]},
        "v-dur",
    )
    assert bad_dur["assets"][0]["passed"] is False
    assert "duration drifted" in bad_dur["assets"][0]["metrics"]["error"]

    _write_silence(wav_path, RATE, channels=STEREO_CHANNELS, seconds=DURATION_S)
    _d, bad_lufs = _call(
        tmp_path,
        stub,
        src,
        {**req, "verb": "verify", "assets": [str(wav_path)]},
        "v-sil",
    )
    assert bad_lufs["assets"][0]["passed"] is False
    assert "silent" in bad_lufs["assets"][0]["metrics"]["error"]

    # Corrupt WAV raising RuntimeError (matching soundfile.LibsndfileError) fails cleanly.
    wav_path.write_bytes(b"not a wav file")
    _d, corrupt = _call(
        tmp_path,
        stub,
        src,
        {**req, "verb": "verify", "assets": [str(wav_path)]},
        "v-corrupt",
    )
    assert corrupt["assets"][0]["passed"] is False
    assert "cannot parse" in corrupt["assets"][0]["metrics"]["error"]


def test_preview_writes_audio_and_generic_previews(tmp_path: Path) -> None:
    stub, src, model, out = _prepare_env(tmp_path)
    source = tmp_path / "low.wav"
    _write_tone(source, LOW_RATE)
    req = _base_request(out, model, source, "prev")
    _call(tmp_path, stub, src, req, "p-run")
    _d, res = _call(
        tmp_path,
        stub,
        src,
        {
            **req,
            "verb": "preview",
            "assets": [str(out / "prev.wav"), str(out / "prev.receipt.json")],
        },
        "p-prev",
    )
    audio_entry, receipt_entry = res["assets"]
    audio_prev = json.loads((out / audio_entry["preview"]).read_text(encoding="utf-8"))
    for key in AUDIO_SCHEMA["required"]:
        assert key in audio_prev, key
    assert audio_prev["preview"] == 1
    assert audio_prev["kind"] == "audio"
    assert len(audio_prev["summary"]) <= SUMMARY_MAX
    assert audio_prev["waveform"]["bins"] == WAVEFORM_BINS

    rec_prev = json.loads((out / receipt_entry["preview"]).read_text(encoding="utf-8"))
    for key in GENERIC_SCHEMA["required"]:
        assert key in rec_prev, key
    assert set(rec_prev) <= set(GENERIC_SCHEMA["properties"])
    assert rec_prev["preview"] == 1
    assert rec_prev["kind"] == "text"
    assert len(rec_prev["summary"]) <= SUMMARY_MAX
    for val in rec_prev["fields"].values():
        assert isinstance(val, (str, int, float, bool)) or val is None


def test_doctor_quick_missing_and_full_roundtrip(tmp_path: Path) -> None:
    stub, src, model, out = _prepare_env(tmp_path)
    req = _base_request(out, model, tmp_path / "unused.wav", "doc")

    _d, quick = _call(tmp_path, stub, src, {**req, "verb": "doctor"}, "doc-quick")
    checks = {c["name"]: c for c in quick["checks"]}
    assert checks["source"]["ok"] is True
    assert checks["model"]["ok"] is True
    assert checks["imports"]["ok"] is True

    _d, missing = _call(
        tmp_path,
        stub,
        tmp_path / "absent",
        {**req, "verb": "doctor", "models": {MODEL_ID: str(tmp_path / "no-model")}},
        "doc-missing",
    )
    m_checks = {c["name"]: c for c in missing["checks"]}
    assert m_checks["source"]["ok"] is False
    assert m_checks["source"]["fix"] == "facet pull lavasr"
    assert m_checks["model"]["ok"] is False
    assert m_checks["model"]["fix"] == "facet pull lavasr"

    _d, full = _call(tmp_path, stub, src, {**req, "verb": "doctor", "depth": "full"}, "doc-full")
    f_checks = {c["name"]: c for c in full["checks"]}
    assert f_checks["roundtrip"]["ok"] is True
    assert "48000 Hz" in f_checks["roundtrip"]["detail"]
