"""The qwen3tts run and verify against stub SDK, engine, whisper and audio.

The runner is a subprocess of the host ``python`` with a stub
``facet_runner_sdk`` on ``PYTHONPATH`` (the pull-time surface the real one
copies in), a stub ``qwen_tts`` engine that records its calls and returns
one second of sine samples, a stub ``faster_whisper`` that records its
calls and returns a scripted transcript, and a stub
``facet_lib.audiopreview`` over real PCM WAVs. The registry's own
``lib/textnorm.py`` is copied into the stub ``facet_lib`` so the WER folds
exactly like the pull-time copy. No model, no network, no GPU: the engine
and whisper "models" are placeholder paths the stubs never read.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "qwen3tts"
RUNNER = PACKAGE / "runner.py"
RATE_HZ = 24_000
TEXT_ES = "Bienvenidos al laboratorio. Hoy probamos una voz nueva en español."
TEXT_EN = "Welcome to the laboratory. Today we are trying a new English voice."
WHISPER_BEAM_SIZE = 5
#: The manifest's word error rate, mirrored from the runner under test.
WER_MAX = 0.05
#: The engine checkpoint ids the runner resolves per model size.
CUSTOM_06 = "qwen3tts-0.6b-customvoice"
BASE_06 = "qwen3tts-0.6b-base"
#: The per-clip speed override the piece-default test speaks at.
OVERRIDE_SPEED = 1.3
RunResult = tuple[subprocess.CompletedProcess[str], dict[str, Any] | None, Path]

#: The pull-time SDK surface the runner touches; the real one is copied in.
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

#: A stub Qwen3-TTS engine: each load and each generation is recorded, and
#: the clips are one second of 220 Hz sine at the engine's rate.
STUB_QWEN = """
import json
import os

import numpy

CALLS = os.environ["STUB_CALLS"]
RATE_HZ = 24000


def _record(item):
    with open(CALLS, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(item) + "\\n")


def _sine():
    ticks = numpy.arange(RATE_HZ, dtype=numpy.float64) / RATE_HZ
    return 0.3 * numpy.sin(2.0 * numpy.pi * 220.0 * ticks)


class Qwen3TTSModel:
    def __init__(self, path):
        self.path = path

    @classmethod
    def from_pretrained(cls, path, **kwargs):
        _record({"call": "load", "path": path})
        return cls(path)

    def generate_custom_voice(self, text=None, language=None, speaker=None,
                              instruct=None, **kwargs):
        _record({"call": "custom", "text": text, "language": language,
                 "speaker": speaker, "instruct": instruct})
        return [_sine()], RATE_HZ

    def generate_voice_clone(self, text=None, language=None, ref_audio=None,
                             ref_text=None, **kwargs):
        _record({"call": "clone", "text": text, "language": language,
                 "ref_audio": ref_audio, "ref_text": ref_text})
        return [_sine()], RATE_HZ
"""

#: A stub faster-whisper: each load and each transcribe is recorded, and the
#: transcripts come from STUB_HEARD in call order.
STUB_WHISPER = """
import json
import os

CALLS = os.environ["STUB_CALLS"]
HEARD = list(json.loads(os.environ["STUB_HEARD"]))


def _record(item):
    with open(CALLS, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(item) + "\\n")


class _Segment:
    def __init__(self, text):
        self.text = text


class WhisperModel:
    def __init__(self, path, device="cpu", compute_type="int8"):
        _record({"call": "load", "path": path, "device": device, "compute_type": compute_type})

    def transcribe(self, path, language=None, beam_size=None, vad_filter=False):
        _record({"call": "transcribe", "path": path, "language": language,
                 "beam_size": beam_size, "vad_filter": vad_filter})
        return [_Segment(HEARD.pop(0))], {"language": language}
"""

#: The audio surface: real PCM WAV reads and writes, identity normalisation.
STUB_AUDIO = """
import math
import wave

import numpy

RATE_HZ = 24000


def _mono(samples):
    if samples.ndim == 1:
        return samples
    return samples.mean(axis=1)


def read_wav(path):
    with wave.open(str(path), "rb") as reader:
        rate = reader.getframerate()
        frames = reader.getnframes()
        channels = reader.getnchannels()
        width = reader.getsampwidth()
        raw = reader.readframes(frames)
    if width == 2:
        data = numpy.frombuffer(raw, dtype=numpy.int16).astype(numpy.float64) / 32768.0
    else:
        data = (numpy.frombuffer(raw, dtype=numpy.uint8).astype(numpy.float64) - 128.0) / 128.0
    if channels > 1:
        data = data.reshape(-1, channels)
    return data, int(rate)


def write_wav(path, samples, rate):
    mono = _mono(numpy.asarray(samples, dtype=numpy.float64))
    pcm = (numpy.clip(mono, -1.0, 1.0) * 32767.0).astype(numpy.int16)
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(int(rate))
        writer.writeframes(pcm.tobytes())


def normalize(samples, rate, _target_lufs):
    return numpy.asarray(samples, dtype=numpy.float64)


def duration_s(samples, rate):
    return len(samples) / rate


def peak_dbfs(samples):
    peak = float(numpy.max(numpy.abs(samples))) if len(samples) else 0.0
    if peak <= 0.0:
        return -1.0
    return max(20.0 * math.log10(peak), -160.0)


def waveform(_samples):
    return {"bins": 1200, "min": [0.0] * 1200, "max": [0.0] * 1200}


def integrated_lufs(_samples, _rate):
    return -18.0


def momentary(_samples, _rate):
    return [-18.0]


def silences(_samples, _rate):
    return []


def clipped_samples(_samples):
    return 0


def digital_dropout_ms(samples, rate):
    if rate <= 0:
        return 0.0
    mono = _mono(samples)
    nonzero = numpy.flatnonzero(mono)
    if nonzero.size == 0:
        return 0.0
    first = int(nonzero[0])
    last = int(nonzero[-1])
    if last - first <= 1:
        return 0.0
    interior = mono[first + 1 : last]
    zeros = interior == 0
    if not zeros.any():
        return 0.0
    padded = numpy.concatenate(([False], zeros, [False]))
    diff = numpy.diff(padded.astype(numpy.int8))
    starts = numpy.flatnonzero(diff == 1)
    ends = numpy.flatnonzero(diff == -1)
    if starts.size == 0:
        return 0.0
    longest = int(numpy.max(ends - starts))
    return longest * 1000.0 / rate
"""


def _stub_dir(tmp_path: Path) -> Path:
    """The PYTHONPATH stub: SDK, engine, whisper, and facet_lib with textnorm."""
    folder = tmp_path / "stub"
    folder.mkdir(exist_ok=True)
    (folder / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    (folder / "qwen_tts.py").write_text(STUB_QWEN, encoding="utf-8")
    (folder / "faster_whisper.py").write_text(STUB_WHISPER, encoding="utf-8")
    facet_lib = folder / "facet_lib"
    facet_lib.mkdir(exist_ok=True)
    (facet_lib / "__init__.py").write_text("", encoding="utf-8")
    (facet_lib / "textnorm.py").write_text(
        (ROOT / "lib" / "textnorm.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (facet_lib / "audiopreview.py").write_text(STUB_AUDIO, encoding="utf-8")
    return folder


def _write_wav(path: Path, frames: int = RATE_HZ) -> None:
    """A simple non-silent PCM16 WAV for cloning samples."""
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(RATE_HZ)
        samples = bytearray()
        for index in range(frames):
            value = int(12000 * math.sin(2 * math.pi * 220 * index / RATE_HZ))
            samples += struct.pack("<h", value)
        writer.writeframes(bytes(samples))


def _models(tmp_path: Path) -> dict[str, str]:
    """Placeholder model dirs for every checkpoint the runner can resolve."""
    paths = {}
    for model_id in (
        CUSTOM_06,
        BASE_06,
        "qwen3tts-1.7b-customvoice",
        "qwen3tts-1.7b-base",
        "faster-whisper-small-qwen3tts",
    ):
        folder = tmp_path / model_id
        folder.mkdir(exist_ok=True)
        paths[model_id] = str(folder)
    return paths


def _read_lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _engine_calls(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [call for call in calls if call.get("call") in ("custom", "clone")]


def _run_verb(
    tmp_path: Path,
    verb: str,
    inputs: dict[str, object],
    assets: list[str],
    heard: list[str],
    tag: str,
    silent: bool = True,
) -> RunResult:
    """One verb as a subprocess over the stub environment, plus its out dir."""
    stub_dir = _stub_dir(tmp_path)
    out = tmp_path / f"out-{tag}"
    out.mkdir(exist_ok=True)
    piece = tmp_path / f"piece-{tag}"
    piece.mkdir(exist_ok=True)
    if silent:
        for asset in assets:
            _write_wav(out / asset)
    calls = tmp_path / f"calls-{tag}.jsonl"
    calls.write_text("", encoding="utf-8")
    request_path = tmp_path / f"{tag}-request.json"
    result_path = tmp_path / f"{tag}-result.json"
    if result_path.exists():
        result_path.unlink()
    request_path.write_text(
        json.dumps(
            {
                "protocol": 1,
                "verb": verb,
                "capability": "qwen3tts.speak",
                "depth": "quick",
                "inputs": inputs,
                "out_dir": str(out),
                "piece_dir": str(piece),
                "models": _models(tmp_path),
                "assets": [str(out / asset) for asset in assets],
            }
        ),
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "PYTHONPATH": str(stub_dir),
        "STUB_CALLS": str(calls),
        "STUB_HEARD": json.dumps(heard),
        "FACET_HOME": str(tmp_path / "facet-home"),
    }
    done = subprocess.run(
        [
            sys.executable,
            str(RUNNER),
            verb,
            "--input",
            str(request_path),
            "--result",
            str(result_path),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else None
    return done, result, out


def _run_inputs(
    tmp_path: Path,
    language: str,
    voice: str,
    text: str,
    tag: str,
    extra: dict[str, object] | None = None,
) -> RunResult:
    """One ``run`` verb for a single stock clip, plus the out dir it wrote."""
    inputs: dict[str, object] = {
        "language": language,
        "voice": voice,
        "model-size": "0.6B",
        "speed": 1.0,
        "target-lufs": -16.0,
        "cache": False,
        "clip": [{"name": f"clip-{tag}", "text": text}],
    }
    if extra:
        inputs.update(extra)
    return _run_verb(tmp_path, "run", inputs, [], [], f"run-{tag}")


def test_run_synthesises_the_spanish_fixture(tmp_path: Path) -> None:
    """The es fixture speaks through the engine in Spanish and lands on disk."""
    done, result, out = _run_inputs(tmp_path, "es", "Serena", TEXT_ES, "es")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert result["assets"][0]["file"] == "clip-es.wav"
    assert (out / "clip-es.wav").is_file()
    assert result["assets"][0]["properties"]["language"] == "es"
    assert result["assets"][0]["properties"]["voice"] == "Serena"
    calls = _engine_calls(_read_lines(tmp_path / "calls-run-es.jsonl"))
    assert len(calls) == 1
    assert calls[0]["language"] == "Spanish"
    assert calls[0]["speaker"] == "Serena"


def test_run_synthesises_the_english_fixture(tmp_path: Path) -> None:
    """The en fixture speaks through the engine in English and lands on disk."""
    done, result, out = _run_inputs(tmp_path, "en", "Ryan", TEXT_EN, "en")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert (out / "clip-en.wav").is_file()
    assert result["assets"][0]["properties"]["language"] == "en"
    calls = _engine_calls(_read_lines(tmp_path / "calls-run-en.jsonl"))
    assert len(calls) == 1
    assert calls[0]["language"] == "English"
    assert calls[0]["speaker"] == "Ryan"


def test_verify_passes_the_synthesised_spanish_clip(tmp_path: Path) -> None:
    """The synthesised es clip verifies: the transcript matches, WER passes."""
    done, _result, run_out = _run_inputs(tmp_path, "es", "Serena", TEXT_ES, "esv")
    assert done.returncode == 0, done.stdout + done.stderr
    verify_out = tmp_path / "out-verify-es"
    verify_out.mkdir(exist_ok=True)
    shutil.copy(run_out / "clip-esv.wav", verify_out / "clip-esv.wav")
    inputs: dict[str, object] = {
        "language": "es",
        "voice": "Serena",
        "model-size": "0.6B",
        "clip": [{"name": "clip-esv", "text": TEXT_ES}],
    }
    done, result, _out = _run_verb(
        tmp_path, "verify", inputs, ["clip-esv.wav"], [TEXT_ES], "verify-es", silent=False
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    entry = result["assets"][0]
    assert entry["passed"] is True
    assert entry["metrics"]["wer"] <= WER_MAX
    assert entry["metrics"]["transcript"] == TEXT_ES
    assert entry["thresholds"]["wer_max"] == WER_MAX


def test_verify_passes_the_synthesised_english_clip(tmp_path: Path) -> None:
    """The synthesised en clip verifies: the transcript matches, WER passes."""
    done, _result, run_out = _run_inputs(tmp_path, "en", "Ryan", TEXT_EN, "env")
    assert done.returncode == 0, done.stdout + done.stderr
    verify_out = tmp_path / "out-verify-en"
    verify_out.mkdir(exist_ok=True)
    shutil.copy(run_out / "clip-env.wav", verify_out / "clip-env.wav")
    inputs: dict[str, object] = {
        "language": "en",
        "voice": "Ryan",
        "model-size": "0.6B",
        "clip": [{"name": "clip-env", "text": TEXT_EN}],
    }
    done, result, _out = _run_verb(
        tmp_path, "verify", inputs, ["clip-env.wav"], [TEXT_EN], "verify-en", silent=False
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert result["assets"][0]["passed"] is True
    assert result["assets"][0]["metrics"]["wer"] <= WER_MAX


def test_per_clip_voice_and_speed_win_over_the_piece(tmp_path: Path) -> None:
    """A clip's own voice and speed reach the engine over the piece defaults."""
    inputs: dict[str, object] = {
        "language": "es",
        "voice": "Serena",
        "speed": 1.0,
        "model-size": "0.6B",
        "cache": False,
        "clip": [{"name": "rapida", "text": TEXT_ES, "voice": "Aiden", "speed": OVERRIDE_SPEED}],
    }
    done, result, out = _run_verb(tmp_path, "run", inputs, [], [], "override")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert result["assets"][0]["properties"]["voice"] == "Aiden"
    assert result["assets"][0]["params"]["speed"] == OVERRIDE_SPEED
    assert (out / "rapida.wav").is_file()
    calls = _engine_calls(_read_lines(tmp_path / "calls-override.jsonl"))
    assert len(calls) == 1
    assert calls[0]["speaker"] == "Aiden"
    assert "faster" in calls[0]["instruct"]


def test_clone_without_consent_is_refused(tmp_path: Path) -> None:
    """A cloning clip without consent fails before any WAV is written."""
    sample = tmp_path / "sample.wav"
    _write_wav(sample)
    inputs: dict[str, object] = {
        "language": "es",
        "voice": "Serena",
        "model-size": "0.6B",
        "cache": False,
        "ref-audio": str(sample),
        "ref-text": "Hola, esta es mi voz.",
        "clip": [{"name": "clon", "text": TEXT_ES}],
    }
    done, _result, out = _run_verb(tmp_path, "run", inputs, [], [], "no-consent")
    assert done.returncode != 0
    assert "consent" in (done.stdout + done.stderr).lower()
    assert not (out / "clon.wav").exists()
    assert not (out / "clon.receipt.json").exists()


def test_clone_without_transcript_is_refused(tmp_path: Path) -> None:
    """A cloning clip without ref-text fails before any WAV is written."""
    sample = tmp_path / "sample.wav"
    _write_wav(sample)
    inputs: dict[str, object] = {
        "language": "es",
        "voice": "Serena",
        "model-size": "0.6B",
        "cache": False,
        "ref-audio": str(sample),
        "consent": True,
        "clip": [{"name": "clon", "text": TEXT_ES}],
    }
    done, _result, out = _run_verb(tmp_path, "run", inputs, [], [], "no-text")
    assert done.returncode != 0
    assert "ref-text" in (done.stdout + done.stderr).lower()
    assert not (out / "clon.wav").exists()


def test_consented_clone_writes_a_receipt_with_the_source(tmp_path: Path) -> None:
    """A consented clone synthesises and records its source sample."""
    sample = tmp_path / "sample.wav"
    _write_wav(sample)
    ref_text = "Hola, esta es mi voz."
    inputs: dict[str, object] = {
        "language": "es",
        "voice": "Serena",
        "model-size": "0.6B",
        "cache": False,
        "ref-audio": str(sample),
        "ref-text": ref_text,
        "consent": True,
        "clip": [{"name": "clon", "text": TEXT_ES}],
    }
    done, result, out = _run_verb(tmp_path, "run", inputs, [], [], "clone")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert (out / "clon.wav").is_file()
    receipt = json.loads((out / "clon.receipt.json").read_text(encoding="utf-8"))
    assert receipt["source"] == str(sample)
    assert receipt["ref_text"] == ref_text
    assert receipt["consent"] is True
    assert receipt["profile"] == "Serena"
    calls = _engine_calls(_read_lines(tmp_path / "calls-clone.jsonl"))
    assert len(calls) == 1
    assert calls[0]["ref_audio"] == str(sample)
    assert calls[0]["ref_text"] == ref_text


def test_run_rejects_an_unknown_language(tmp_path: Path) -> None:
    """A language outside es/en fails naming the known ones."""
    done, _result, _out = _run_inputs(tmp_path, "fr", "Serena", TEXT_ES, "fr")
    assert done.returncode != 0
    assert "es" in (done.stdout + done.stderr)


def test_emotion_colours_the_delivery_direction(tmp_path: Path) -> None:
    """An emotion without instruct reaches the engine as a tone direction."""
    done, _result, _out = _run_inputs(
        tmp_path, "es", "Serena", TEXT_ES, "emo", extra={"emotion": "happy"}
    )
    assert done.returncode == 0, done.stdout + done.stderr
    calls = _engine_calls(_read_lines(tmp_path / "calls-run-emo.jsonl"))
    assert len(calls) == 1
    assert "happy" in calls[0]["instruct"]


def test_instruct_wins_over_emotion(tmp_path: Path) -> None:
    """An explicit instruct replaces the emotion-derived direction entirely."""
    done, _result, _out = _run_inputs(
        tmp_path,
        "es",
        "Serena",
        TEXT_ES,
        "ins",
        extra={"emotion": "sad", "instruct": "Whisper like a secret."},
    )
    assert done.returncode == 0, done.stdout + done.stderr
    calls = _engine_calls(_read_lines(tmp_path / "calls-run-ins.jsonl"))
    assert len(calls) == 1
    assert calls[0]["instruct"] == "Whisper like a secret."


def test_each_size_loads_its_own_stock_checkpoint(tmp_path: Path) -> None:
    """Stock synthesis loads the CustomVoice checkpoint of the named size."""
    for tag, wanted in (("s06", CUSTOM_06), ("s17", "qwen3tts-1.7b-customvoice")):
        size = "0.6B" if tag == "s06" else "1.7B"
        inputs: dict[str, object] = {
            "language": "es",
            "voice": "Serena",
            "model-size": size,
            "speed": 1.0,
            "cache": False,
            "clip": [{"name": f"clip-{tag}", "text": TEXT_ES}],
        }
        done, _result, _out = _run_verb(tmp_path, "run", inputs, [], [], f"size-{tag}")
        assert done.returncode == 0, done.stdout + done.stderr
        loads = [
            call
            for call in _read_lines(tmp_path / f"calls-size-{tag}.jsonl")
            if call.get("call") == "load"
        ]
        assert len(loads) == 1
        assert loads[0]["path"].endswith(wanted)


def test_clone_loads_the_base_checkpoint_of_its_size(tmp_path: Path) -> None:
    """Zero-shot cloning loads the Base checkpoint, not the stock one."""
    sample = tmp_path / "sample.wav"
    _write_wav(sample)
    for tag, size, wanted in (
        ("c06", "0.6B", BASE_06),
        ("c17", "1.7B", "qwen3tts-1.7b-base"),
    ):
        inputs: dict[str, object] = {
            "language": "es",
            "voice": "Serena",
            "model-size": size,
            "cache": False,
            "ref-audio": str(sample),
            "ref-text": "Hola, esta es mi voz.",
            "consent": True,
            "clip": [{"name": f"clon-{tag}", "text": TEXT_ES}],
        }
        done, _result, _out = _run_verb(tmp_path, "run", inputs, [], [], f"clone-{tag}")
        assert done.returncode == 0, done.stdout + done.stderr
        lines = _read_lines(tmp_path / f"calls-clone-{tag}.jsonl")
        loads = [call for call in lines if call.get("call") == "load"]
        assert len(loads) == 1
        assert loads[0]["path"].endswith(wanted)
        assert _engine_calls(lines)[0]["call"] == "clone"


def test_a_cached_clone_still_writes_its_receipt(tmp_path: Path) -> None:
    """A cache hit on a cloning clip re-synthesises nothing but keeps the trail."""
    sample = tmp_path / "sample.wav"
    _write_wav(sample)
    inputs: dict[str, object] = {
        "language": "es",
        "voice": "Serena",
        "model-size": "0.6B",
        "cache": True,
        "ref-audio": str(sample),
        "ref-text": "Hola, esta es mi voz.",
        "consent": True,
        "clip": [{"name": "clon-cache", "text": TEXT_ES}],
    }
    done, _result, _out = _run_verb(tmp_path, "run", inputs, [], [], "clone-warm")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (_out / "clon-cache.receipt.json").is_file()
    verify_out = tmp_path / "out-clone-warm-v"
    verify_out.mkdir(exist_ok=True)
    shutil.copy(_out / "clon-cache.wav", verify_out / "clon-cache.wav")
    done, _result, _out = _run_verb(
        tmp_path,
        "verify",
        inputs,
        ["clon-cache.wav"],
        [TEXT_ES],
        "clone-warm-v",
        silent=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    done, result, out_hit = _run_verb(tmp_path, "run", inputs, [], [], "clone-hit")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert result["assets"][0]["properties"]["cached"] is True
    hit_receipt = out_hit / "clon-cache.receipt.json"
    assert hit_receipt.is_file()
    assert json.loads(hit_receipt.read_text(encoding="utf-8"))["consent"] is True
