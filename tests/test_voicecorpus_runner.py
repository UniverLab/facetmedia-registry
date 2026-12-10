"""The voicecorpus runner with stub SDK, stub speechbrain and fake audio."""

from __future__ import annotations

import json
import math
import os
import struct
import subprocess
import sys
import wave
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "voicecorpus"
RUNNER = PACKAGE / "runner.py"
OUT_RATE = 24000
PCM_16 = 2
DEFAULT_THRESHOLD = 0.55
SMALL_CORPUS_S = 60


def _python() -> str:
    venv = PACKAGE / ".venv" / "bin" / "python"
    if venv.exists():
        return str(venv)
    return sys.executable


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
        values = {rest[i]: rest[i + 1] for i in range(0, len(rest), 2)}
        result = self._verbs[verb](Request.from_file(values["--input"]))
        Path(values["--result"]).write_text(json.dumps(result))
        return 0

    def main(self):
        raise SystemExit(self.run(sys.argv[1:]))
"""

STUB_SB = r"""
import json
import os
import numpy as np


class _Emb:
    def __init__(self, arr):
        self._arr = arr

    def detach(self):
        return self

    def cpu(self):
        return self

    def numpy(self):
        return self._arr


class EncoderClassifier:
    @classmethod
    def from_hparams(cls, source, savedir, run_opts=None):
        inst = cls()
        inst.source = source
        inst.savedir = savedir
        inst.run_opts = run_opts or {}
        return inst

    def encode_batch(self, tensor):
        # Deterministic embedding: encode dominant frequency so different synthetic
        # "speakers" (different tones) are separable, same tones are similar.
        arr = tensor.detach().cpu().numpy().reshape(-1).astype(np.float64)
        if arr.size < 32:
            base = np.zeros(192, dtype=np.float32)
            base[0] = 1.0
            return _Emb(base.reshape(1, 1, -1))
        # Zero-crossing rate as frequency proxy (scale to be discriminative).
        zc = float(np.mean(np.abs(np.diff(np.sign(arr)))) / 2.0)
        # Autocorrelation at lags to capture pitch.
        arr = arr - np.mean(arr)
        energy = float(np.dot(arr, arr) + 1e-9)
        lags = [20, 30, 40, 60, 80, 120]  # cover ~133-800Hz at 16kHz
        feats = [zc * 30.0]
        for lag in lags:
            if lag < arr.size:
                ac = float(np.dot(arr[:-lag], arr[lag:]) / energy)
            else:
                ac = 0.0
            feats.append(ac)
        base = np.zeros(192, dtype=np.float32)
        for i, v in enumerate(feats):
            base[i] = v
        norm = float(np.linalg.norm(base) + 1e-9)
        base = base / norm
        return _Emb(base.reshape(1, 1, -1))
"""


STUB_TORCH = """
import numpy as np

float32 = np.float32


class _NoGrad:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False


def no_grad():
    return _NoGrad()


class Tensor:
    def __init__(self, arr):
        self._arr = np.asarray(arr, dtype=np.float32)

    def unsqueeze(self, dim):
        return Tensor(np.expand_dims(self._arr, axis=dim))

    def detach(self):
        return self

    def cpu(self):
        return self

    def numpy(self):
        return np.asarray(self._arr)


def tensor(data, dtype=None):
    arr = np.asarray(data, dtype=dtype if dtype is not None else np.float32)
    return Tensor(arr)
"""

STUB_SOUNDFILE = """
import wave
import numpy as np


def read(path, dtype="float64"):
    with wave.open(str(path), "rb") as w:
        n = w.getnframes()
        ch = w.getnchannels()
        sw = w.getsampwidth()
        rate = w.getframerate()
        data = w.readframes(n)
    if sw == 2:
        arr = np.frombuffer(data, dtype=np.int16).astype(np.float64) / 32767.0
    elif sw == 4:
        arr = np.frombuffer(data, dtype=np.int32).astype(np.float64) / 2147483647.0
    else:
        raise ValueError(f"unsupported sample width {sw}")
    if ch > 1:
        arr = arr.reshape(-1, ch)
    if dtype == "float32":
        arr = arr.astype(np.float32)
    elif dtype == "float64":
        arr = arr.astype(np.float64)
    return arr, rate


def write(path, data, rate, subtype=None):
    arr = np.asarray(data)
    if arr.ndim == 1:
        ch = 1
    else:
        ch = arr.shape[1]
    if subtype == "PCM_16" or subtype is None:
        if np.issubdtype(arr.dtype, np.integer):
            pcm = arr.astype(np.int16)
        else:
            pcm = np.clip(arr, -1.0, 1.0)
            pcm = np.rint(pcm * 32767.0).astype(np.int16)
        sw = 2
    else:
        raise ValueError(f"unsupported subtype {subtype}")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(sw)
        w.setframerate(int(rate))
        w.writeframes(pcm.tobytes())
"""


def _stub_dir(tmp_path: Path) -> Path:
    stub = tmp_path / "stub"
    stub.mkdir(parents=True)
    (stub / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    stub_pyloudnorm = """
class Meter:
    def __init__(self, rate):
        self.rate = rate
    def integrated_loudness(self, data):
        return -20.0
"""
    (stub / "torch.py").write_text(STUB_TORCH, encoding="utf-8")
    (stub / "torchaudio.py").write_text("# stub\n", encoding="utf-8")
    (stub / "soundfile.py").write_text(STUB_SOUNDFILE, encoding="utf-8")
    (stub / "pyloudnorm.py").write_text(stub_pyloudnorm, encoding="utf-8")
    sb = stub / "speechbrain"
    sb.mkdir()
    (sb / "__init__.py").write_text("", encoding="utf-8")
    inf = sb / "inference"
    inf.mkdir()
    (inf / "__init__.py").write_text("", encoding="utf-8")
    (inf / "speaker.py").write_text(STUB_SB, encoding="utf-8")
    facet_lib = stub / "facet_lib"
    facet_lib.mkdir()
    (facet_lib / "__init__.py").write_text("", encoding="utf-8")
    (facet_lib / "audiopreview.py").write_text(
        (ROOT / "lib" / "audiopreview.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    return stub


def _write_wav(path: Path, samples: list[float], rate: int = 16000) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        for sample in samples:
            clipped = max(-1.0, min(1.0, float(sample)))
            w.writeframes(struct.pack("<h", int(round(clipped * 32767))))


def _tone(freq: float, seconds: float, rate: int = 16000, amp: float = 0.2) -> list[float]:
    n = int(rate * seconds)
    return [amp * math.sin(2 * math.pi * freq * i / rate) for i in range(n)]


def _write_wav_stereo(path: Path, left: list[float], right: list[float], rate: int = 24000) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        for left_sample, right_sample in zip(left, right, strict=True):
            for sample in (left_sample, right_sample):
                clipped = max(-1.0, min(1.0, float(sample)))
                w.writeframes(struct.pack("<h", int(round(clipped * 32767))))


def _make_audio(
    path: Path, segments_spec: list[tuple[float, float, float]], total: float = 23.0
) -> None:
    rate = 16000
    audio = [0.0] * int(rate * total)
    for start, end, freq in segments_spec:
        s0, s1 = int(start * rate), int(end * rate)
        for i in range(s0, min(s1, len(audio))):
            t = (i - s0) / rate
            env = min(1.0, t * 20, (end - start - t) * 20)
            audio[i] = 0.25 * env * math.sin(2 * math.pi * freq * t)
    _write_wav(path, audio, rate)


def _write_transcript(path: Path, segs: list[tuple[float, float, str]]) -> None:
    data = {
        "language": "en",
        "language_probability": 1.0,
        "duration_s": 23.0,
        "model": "small",
        "segments": [
            {
                "start_s": s,
                "end_s": e,
                "text": t,
                "avg_logprob": -0.2,
                "no_speech_prob": 0.01,
                "words": [],
            }
            for s, e, t in segs
        ],
    }
    path.write_text(json.dumps(data), encoding="utf-8")


def _request(
    verb: str,
    inputs: dict,
    out_dir: Path,
    piece_dir: Path,
    models: dict,
    assets: list[str] | None = None,
) -> dict:
    return {
        "verb": verb,
        "capability": "voicecorpus.extract",
        "depth": "quick",
        "inputs": inputs,
        "out_dir": str(out_dir),
        "piece_dir": str(piece_dir),
        "models": {k: str(v) for k, v in models.items()},
        "assets": assets or [],
    }


def _invoke(
    tmp_path: Path, request: dict, tag: str
) -> tuple[subprocess.CompletedProcess[str], dict | None]:
    stub = _stub_dir(tmp_path / f"{tag}-stub")
    req_path = tmp_path / f"{tag}-req.json"
    res_path = tmp_path / f"{tag}-res.json"
    req_path.write_text(json.dumps(request), encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(stub)}
    done = subprocess.run(
        [
            _python(),
            str(RUNNER),
            request["verb"],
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
    result = json.loads(res_path.read_text(encoding="utf-8")) if res_path.exists() else None
    return done, result


def _setup(tmp_path: Path) -> tuple[dict, Path, Path]:
    out = tmp_path / "out"
    out.mkdir()
    piece = tmp_path / "piece"
    piece.mkdir()
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    (model_dir / "dummy.txt").write_text("x", encoding="utf-8")

    audio = piece / "recording.wav"
    ref = piece / "speaker-ref.wav"
    transcript = piece / "recording.json"
    # Speaker A 180Hz, Speaker B 260Hz
    _make_audio(
        audio,
        [
            (0.0, 3.5, 180),
            (3.8, 7.2, 260),
            (7.5, 11.0, 180),
            (11.3, 14.8, 260),
            (15.0, 18.6, 180),
            (18.9, 22.4, 180),
        ],
    )
    _write_wav(ref, _tone(180, 8.0), 16000)
    _write_transcript(
        transcript,
        [
            (0.0, 3.5, "a one"),
            (3.8, 7.2, "b one"),
            (7.5, 11.0, "a two"),
            (11.3, 14.8, "b two"),
            (15.0, 18.6, "a three"),
            (18.9, 22.4, "a four"),
        ],
    )
    inputs = {
        "audio": str(audio),
        "transcript": str(transcript),
        "reference": str(ref),
        "name": "speaker",
        "threshold": 0.55,
        "min-seconds": 7,
        "max-seconds": 30,
    }
    models = {"ecapa-voxceleb": model_dir}
    return inputs, out, piece, models


def _setup_with(*args, **kwargs):
    return _setup(*args, **kwargs)


def test_run_writes_clips_and_corpus(tmp_path: Path) -> None:
    inputs, out, piece, models = _setup(tmp_path)
    req = _request("run", inputs, out, piece, models)
    done, result = _invoke(tmp_path, req, "run")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assets = result["assets"]
    wavs = [a for a in assets if a["file"].endswith(".wav")]
    jsons = [a for a in assets if a["file"].endswith(".corpus.json")]
    assert wavs, assets
    assert len(jsons) == 1
    corpus_path = out / jsons[0]["file"]
    data = json.loads(corpus_path.read_text(encoding="utf-8"))
    assert data["total_clips"] == len(wavs)
    assert data["threshold"] == DEFAULT_THRESHOLD
    assert data["model_id"] == "ecapa-voxceleb"
    assert isinstance(data["segments_kept"], int)
    assert isinstance(data["segments_dropped"], int)
    assert data["segments_kept"] > 0
    assert math.isclose(
        data["total_seconds"], sum(c["seconds"] for c in data["clips"]), abs_tol=0.01
    )
    assert data["clips"]
    for clip in data["clips"]:
        for key in ("file", "start", "end", "seconds", "similarity", "text"):
            assert key in clip
        assert clip["end"] > clip["start"]
        assert clip["seconds"] > 0
    # Receipt/properties carry model id, threshold and segment counts.
    props = jsons[0]["properties"]
    assert props["model_id"] == "ecapa-voxceleb"
    assert props["threshold"] == DEFAULT_THRESHOLD
    assert props["segments_kept"] == data["segments_kept"]
    assert props["segments_dropped"] == data["segments_dropped"]
    # All wavs exist and are 24k mono 16-bit
    for a in wavs:
        p = out / a["file"]
        assert p.is_file()
        with wave.open(str(p), "rb") as w:
            assert w.getframerate() == OUT_RATE
            assert w.getnchannels() == 1
            assert w.getsampwidth() == PCM_16


def test_run_fails_when_no_clips_found(tmp_path: Path) -> None:
    inputs, out, piece, models = _setup(tmp_path)
    # Reference is a different speaker than any segment.
    ref = Path(inputs["reference"])
    _write_wav(ref, _tone(800, 8.0), 16000)
    inputs["threshold"] = 0.9
    req = _request("run", inputs, out, piece, models)
    done, result = _invoke(tmp_path, req, "noclips")
    assert done.returncode != 0
    assert "no clip" in (done.stderr + done.stdout).lower()
    msg = (done.stderr + done.stdout).lower()
    assert "threshold" in msg or "reference" in msg


def test_run_rejects_inverted_bounds(tmp_path: Path) -> None:
    inputs, out, piece, models = _setup(tmp_path)
    inputs["min-seconds"] = 20
    inputs["max-seconds"] = 10
    req = _request("run", inputs, out, piece, models)
    done, _ = _invoke(tmp_path, req, "bounds")
    assert done.returncode != 0
    msg = (done.stderr + done.stdout).lower()
    assert "min-seconds" in msg and "max-seconds" in msg


def test_run_warns_when_corpus_under_60s(tmp_path: Path) -> None:
    inputs, out, piece, models = _setup(tmp_path)
    inputs["threshold"] = 0.55
    inputs["min-seconds"] = 7
    inputs["max-seconds"] = 15
    req = _request("run", inputs, out, piece, models)
    done, result = _invoke(tmp_path, req, "warn")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    corpus_json = next(a for a in result["assets"] if a["file"].endswith(".corpus.json"))
    data = json.loads((out / corpus_json["file"]).read_text(encoding="utf-8"))
    assert data["total_seconds"] < SMALL_CORPUS_S
    assert data["warnings"]
    assert any("60 s" in warning for warning in data["warnings"])
    assert "WARNING" in done.stderr


def test_verify_passes_for_fresh_output(tmp_path: Path) -> None:
    inputs, out, piece, models = _setup(tmp_path)
    req = _request("run", inputs, out, piece, models)
    done, result = _invoke(tmp_path, req, "runv")
    assert done.returncode == 0, done.stdout + done.stderr
    assets = [str(out / a["file"]) for a in result["assets"] if a["file"].endswith(".wav")]
    vreq = _request("verify", inputs, out, piece, models, assets=assets)
    done, vresult = _invoke(tmp_path, vreq, "verify")
    assert done.returncode == 0, done.stdout + done.stderr
    assert vresult is not None
    for a in vresult["assets"]:
        assert a["passed"] is True, a


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        ("too_short", "duration"),
        ("too_long", "duration"),
        ("sample_rate", "sample rate"),
        ("channels", "channels"),
        ("peak", "peak"),
        ("similarity", "similarity"),
    ],
)
def test_verify_names_clips_that_fail_each_check(
    tmp_path: Path, failure: str, expected: str
) -> None:
    inputs, out, piece, models = _setup(tmp_path)
    clip = out / "clip-001.wav"
    if failure == "channels":
        tone = _tone(180, 8.0, rate=OUT_RATE)
        _write_wav_stereo(clip, tone, tone)
    else:
        rate = 16000 if failure == "sample_rate" else OUT_RATE
        frequency = 800 if failure == "similarity" else 180
        amplitude = 1.0 if failure == "peak" else 0.2
        _write_wav(clip, _tone(frequency, 8.0, rate=rate, amp=amplitude), rate)
    if failure == "too_short":
        inputs["min-seconds"] = 9
    elif failure == "too_long":
        inputs["max-seconds"] = 7
    elif failure == "similarity":
        inputs["threshold"] = 0.9

    req = _request("verify", inputs, out, piece, models, assets=[str(clip)])
    done, result = _invoke(tmp_path, req, f"verify-{failure}")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    verdict = result["assets"][0]
    assert verdict["file"] == clip.name
    assert verdict["passed"] is False
    assert expected in verdict["metrics"]["error"]


def test_preview_writes_generic_preview(tmp_path: Path) -> None:
    inputs, out, piece, models = _setup(tmp_path)
    req = _request("run", inputs, out, piece, models)
    done, result = _invoke(tmp_path, req, "runp")
    assert done.returncode == 0, done.stdout + done.stderr
    corpus_file = [a["file"] for a in result["assets"] if a["file"].endswith(".corpus.json")][0]
    preq = _request("preview", inputs, out, piece, models, assets=[str(out / corpus_file)])
    done, presult = _invoke(tmp_path, preq, "preview")
    assert done.returncode == 0, done.stdout + done.stderr
    assert presult is not None
    preview_path = out / presult["assets"][0]["preview"]
    data = json.loads(preview_path.read_text(encoding="utf-8"))
    assert data["preview"] == 1
    assert data["kind"] == "text"
    assert "clips" in data["fields"]


def test_doctor_quick_reports_imports_and_model(tmp_path: Path) -> None:
    inputs, out, piece, models = _setup(tmp_path)
    req = _request("doctor", inputs, out, piece, models)
    done, result = _invoke(tmp_path, req, "doctor")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    names = [c["name"] for c in result["checks"]]
    assert "imports" in names
    assert "model" in names
