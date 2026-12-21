"""The cohere-transcribe runner against stubs, no model and no network.

The runner is a subprocess of the host ``python`` with a stub
``facet_runner_sdk`` on ``PYTHONPATH`` (the pull-time surface the real one
copies in), a stub ``sherpa_onnx`` that records every recognizer build and
returns scripted results, and a stub ``av`` that returns scripted samples.
The registry's own ``lib/textnorm.py`` is copied into the stub
``facet_lib``. These cases check the arguments the runner hands the
recognizer, the three assets it writes, and the verify rules — which are
exactly where the Nano contract lives: one threshold, timed words, and no
confidence anywhere.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "cohere-transcribe"
RUNNER = PACKAGE / "runner.py"

#: What the stub recognizer claims it heard, unless a case says otherwise.
HEARD = "The harbour crew tests the short-form pipeline end to end."
#: The manifest's model id for the only ``model`` value.
MODEL_ID = "cohere-nano-transcribe"
#: The pinned tool the run record must carry.
TOOL = {"name": "sherpa-onnx", "version": "2.0.4"}
#: The manifest's only threshold, mirrored so the verdict states it.
WER_MAX = 0.10
VERIFIER = "cohere-nano@7c4a1d9"
#: The three assets every run writes, and the two cues a long stretch becomes.
EXPECTED_ASSETS = 3
EXPECTED_CUES = 2
#: The scripted clip lengths the BPE and cue-cut cases decode.
BPE_SECONDS = 2.0
#: The WER on each side of the boundary for a ten-word reference.
WER_AT_BOUNDARY = 0.10
WER_OVER_BOUNDARY = 0.20
#: A ten-word reference: one substitution is exactly the WER boundary.
REFERENCE = "the harbour crew tests the short form line today twice"
ONE_OFF = "the harbour crew tests the short form line today thrice"
TWO_OFF = "the harbour crew tests the short form line now always"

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

#: A stub recognizer: every build is recorded, every decode is scripted.
STUB_SHERPA = """
import json
import os

CALLS = os.environ["STUB_CALLS"]
HEARD = os.environ.get("STUB_HEARD", "x")
TOKENS = os.environ.get("STUB_TOKENS", "")
STAMPS = os.environ.get("STUB_STAMPS", "")
LANG = os.environ.get("STUB_LANG", "")


def _record(item):
    with open(CALLS, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(item) + "\\n")


class _Stream:
    def accept_waveform(self, sample_rate, samples):
        _record({"call": "waveform", "sample_rate": sample_rate, "samples": len(samples)})


class _Result:
    def __init__(self):
        self.text = HEARD
        self.tokens = json.loads(TOKENS) if TOKENS else []
        self.timestamps = json.loads(STAMPS) if STAMPS else []
        self.language = LANG


__version__ = "2.0.4"


class OfflineRecognizer:
    @classmethod
    def from_whisper(cls, encoder=None, decoder=None, tokens=None,
                     language=None, task=None, provider=None, **kwargs):
        _record({"call": "load", "encoder": encoder, "decoder": decoder,
                 "tokens": tokens, "language": language, "task": task,
                 "provider": provider})
        return cls()

    def create_stream(self):
        return _Stream()

    def decode_stream(self, stream):
        _record({"call": "decode"})

    def get_result(self, stream):
        return _Result()
"""

#: A stub decoder: the clip is scripted silence of a scripted length.
STUB_AV = """
import os


class _Array:
    def __init__(self, rows):
        self._rows = rows

    def tolist(self):
        return self._rows


class _Part:
    def __init__(self, samples):
        self._samples = samples

    def to_ndarray(self):
        return _Array([list(self._samples)])


class _Resampler:
    def __init__(self, format=None, layout=None, rate=None):
        self.rate = rate

    def resample(self, frame):
        return [_Part(frame.samples)]


class _Frame:
    def __init__(self, samples):
        self.samples = samples


class _Streams:
    def __init__(self):
        self.audio = [object()]


class _Container:
    def __init__(self, samples):
        self.streams = _Streams()
        self._samples = samples

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def decode(self, stream):
        return [_Frame(self._samples)]


def AudioResampler(format=None, layout=None, rate=None):
    return _Resampler(format=format, layout=layout, rate=rate)


def open(path):
    count = int(os.environ.get("STUB_SAMPLES", "16000"))
    return _Container([0.0] * count)


__version__ = "18.1.0"
"""


def _stub_dir(tmp_path: Path) -> Path:
    """The PYTHONPATH stub: SDK, sherpa-onnx, av and facet_lib with textnorm."""
    folder = tmp_path / "stub"
    folder.mkdir()
    (folder / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    (folder / "sherpa_onnx.py").write_text(STUB_SHERPA, encoding="utf-8")
    (folder / "av.py").write_text(STUB_AV, encoding="utf-8")
    facet_lib = folder / "facet_lib"
    facet_lib.mkdir()
    (facet_lib / "__init__.py").write_text("", encoding="utf-8")
    (facet_lib / "textnorm.py").write_text(
        (ROOT / "lib" / "textnorm.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    return folder


def _request(
    out: Path,
    piece: Path,
    inputs: dict[str, object],
    models: dict[str, Path],
    verb: str = "run",
    depth: str = "quick",
    assets: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "protocol": 1,
        "verb": verb,
        "capability": "cohere-transcribe.transcribe",
        "depth": depth,
        "inputs": inputs,
        "out_dir": str(out),
        "piece_dir": str(piece),
        "models": {model_id: str(path) for model_id, path in models.items()},
        "assets": assets or [],
    }


def _invoke(
    tmp_path: Path, request: dict[str, Any], tag: str, extra_env: dict[str, str] | None = None
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None, Path]:
    """One runner verb as a subprocess over the stub environment."""
    stub_dir = _stub_dir(tmp_path)
    request_path = tmp_path / f"{tag}-request.json"
    result_path = tmp_path / f"{tag}-result.json"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    env = {
        **os.environ,
        "PYTHONPATH": str(stub_dir),
        "STUB_CALLS": str(tmp_path / f"{tag}-calls.jsonl"),
        "STUB_HEARD": HEARD,
        "STUB_SAMPLES": "16000",
        **(extra_env or {}),
    }
    (tmp_path / f"{tag}-calls.jsonl").touch()
    done = subprocess.run(
        [
            sys.executable,
            str(RUNNER),
            str(request["verb"]),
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
    return done, result, tmp_path / f"{tag}-calls.jsonl"


def _calls(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _model_dirs(tmp_path: Path) -> dict[str, Path]:
    """One directory per manifest model id; the stub never reads their content."""
    path = tmp_path / MODEL_ID
    path.mkdir()
    return {MODEL_ID: path}


def _run(
    tmp_path: Path, inputs: dict[str, object], tag: str, extra_env: dict[str, str] | None = None
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None, list[dict[str, Any]]]:
    """One ``run`` verb as a subprocess over the stub environment."""
    out = tmp_path / "out"
    out.mkdir()
    piece = tmp_path / "piece"
    piece.mkdir()
    request = _request(out, piece, inputs, _model_dirs(tmp_path))
    done, result, calls_path = _invoke(tmp_path, request, tag, extra_env)
    return done, result, _calls(calls_path)


def _loads(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [call for call in calls if call.get("call") == "load"]


def _inputs(**extra: object) -> dict[str, object]:
    """The reference piece's fields, with whatever the case adds."""
    return {
        "audio": "sample.wav",
        "name": "sample",
        "language": "en",
        **extra,
    }


def _sidecar(tmp_path: Path) -> dict[str, Any]:
    return json.loads((tmp_path / "out" / "sample.json").read_text(encoding="utf-8"))


def test_the_default_model_is_nano_on_the_cpu_provider(tmp_path: Path) -> None:
    """No ``model`` input: nano loads with the CPU provider and every record names it."""
    done, result, calls = _run(tmp_path, _inputs(), "default-model")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    loads = _loads(calls)
    assert len(loads) == 1
    assert loads[0]["encoder"].endswith(f"{MODEL_ID}/encoder.onnx")
    assert loads[0]["decoder"].endswith(f"{MODEL_ID}/decoder.onnx")
    assert loads[0]["tokens"].endswith(f"{MODEL_ID}/tokens.txt")
    assert loads[0]["task"] == "transcribe"
    assert loads[0]["provider"] == "cpu"
    asset = result["assets"][0]
    assert asset["params"]["model"] == "nano"
    assert asset["properties"]["model"] == "nano"
    assert _sidecar(tmp_path)["model"] == "nano"


def test_an_unknown_model_fails_before_anything_loads(tmp_path: Path) -> None:
    """A value outside the enum is a hard error; sherpa-onnx is never touched."""
    done, result, calls = _run(tmp_path, _inputs(model="2b"), "bad-model")
    assert done.returncode != 0
    assert result is None
    assert calls == []


def test_named_language_reaches_the_recognizer(tmp_path: Path) -> None:
    """``language = "es"`` is the recognizer's language, not a guess."""
    done, result, calls = _run(tmp_path, _inputs(language="es"), "spanish")
    assert done.returncode == 0, done.stdout + done.stderr
    assert _loads(calls)[0]["language"] == "es"
    assert _sidecar(tmp_path)["language"] == "es"


def test_auto_language_lets_the_backend_detect(tmp_path: Path) -> None:
    """``language = "auto"`` reaches the backend empty, the detect-me signal."""
    done, result, calls = _run(tmp_path, _inputs(language="auto"), "auto")
    assert done.returncode == 0, done.stdout + done.stderr
    assert _loads(calls)[0]["language"] == ""


def test_the_run_writes_three_assets_with_inputs_seed_and_tool(tmp_path: Path) -> None:
    """The txt, srt and json land beside the record that names inputs, seed, tool."""
    done, result, _calls = _run(tmp_path, _inputs(), "assets")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert result["tool"] == TOOL
    assert len(result["assets"]) == EXPECTED_ASSETS
    out = tmp_path / "out"
    assert (out / "sample.txt").read_text(encoding="utf-8").strip() == HEARD
    assert (out / "sample.srt").read_text(encoding="utf-8").startswith("1\n00:00:00,000 --> ")
    assert len(_sidecar(tmp_path)["segments"]) == 1
    for asset in result["assets"]:
        assert asset["inputs"] == ["sample.wav"]
        assert asset["seed"] is None
        assert asset["properties"]["words"] == len(HEARD.split())


def test_the_record_has_no_glossary_and_names_the_mode(tmp_path: Path) -> None:
    """Params carry the manifest's inputs under their own names, nothing else."""
    done, result, _calls = _run(tmp_path, _inputs(), "params")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    params = result["assets"][0]["params"]
    assert params == {
        "audio": "sample.wav",
        "language": "en",
        "model": "nano",
        "name": "sample",
        "mode": "clean",
    }


def test_clean_mode_drops_bracketed_markers(tmp_path: Path) -> None:
    """Clean is the default surface: ``[music]`` never reaches the transcript."""
    heard = "Intro [music] harbour crew"
    done, result, _calls = _run(
        tmp_path, _inputs(), "clean", {"STUB_HEARD": heard, "STUB_SAMPLES": "32000"}
    )
    assert done.returncode == 0, done.stdout + done.stderr
    text = (tmp_path / "out" / "sample.txt").read_text(encoding="utf-8")
    assert text == "Intro harbour crew\n"


def test_verbatim_mode_keeps_the_model_text_untouched(tmp_path: Path) -> None:
    """Verbatim keeps every marker, exactly as the model wrote it."""
    heard = "Intro [music] harbour crew"
    done, result, _calls = _run(
        tmp_path, _inputs(mode="verbatim"), "verbatim", {"STUB_HEARD": heard}
    )
    assert done.returncode == 0, done.stdout + done.stderr
    text = (tmp_path / "out" / "sample.txt").read_text(encoding="utf-8")
    assert text == heard + "\n"


def test_bpe_pieces_group_into_words_with_stamps(tmp_path: Path) -> None:
    """``▁`` starts a word; each word spans its first piece's stamp to the next."""
    tokens = json.dumps(["▁The", "▁harbour", "▁crew", "▁tests"])
    stamps = json.dumps([0.0, 0.5, 0.9, 1.4])
    done, result, _calls = _run(
        tmp_path,
        _inputs(),
        "bpe",
        {"STUB_TOKENS": tokens, "STUB_STAMPS": stamps, "STUB_SAMPLES": "32000"},
    )
    assert done.returncode == 0, done.stdout + done.stderr
    words = _sidecar(tmp_path)["segments"][0]["words"]
    assert [word["word"] for word in words] == ["The", "harbour", "crew", "tests"]
    assert words[0] == {"start_s": 0.0, "end_s": 0.5, "word": "The"}
    assert words[-1]["end_s"] == BPE_SECONDS


def test_a_long_stretch_is_cut_into_bounded_cues(tmp_path: Path) -> None:
    """Thirty-five words without a pause become two cues, not one long one."""
    heard = " ".join(f"word{index}" for index in range(35))
    done, result, _calls = _run(tmp_path, _inputs(), "cues", {"STUB_HEARD": heard})
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert len(_sidecar(tmp_path)["segments"]) == EXPECTED_CUES
    cues = (tmp_path / "out" / "sample.srt").read_text(encoding="utf-8")
    assert cues.startswith("1\n") and "\n2\n" in cues
    lines = (tmp_path / "out" / "sample.txt").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == EXPECTED_CUES


def test_word_times_cover_the_clip(tmp_path: Path) -> None:
    """Fallback alignment starts at zero and ends at the clip's duration."""
    done, result, _calls = _run(tmp_path, _inputs(), "times")
    assert done.returncode == 0, done.stdout + done.stderr
    words = _sidecar(tmp_path)["segments"][0]["words"]
    assert words[0]["start_s"] == 0.0
    assert words[-1]["end_s"] == 1.0
    assert _sidecar(tmp_path)["duration_s"] == 1.0


def _transcript_case(
    tmp_path: Path, tag: str, transcript: str, expect: str | None
) -> dict[str, Any]:
    """A transcript with a hand-built sidecar, judged by the verify verb."""
    out = tmp_path / "out"
    out.mkdir()
    (out / "sample.txt").write_text(transcript, encoding="utf-8")
    words = [
        {"start_s": round(index * 0.1, 3), "end_s": round((index + 1) * 0.1, 3), "word": token}
        for index, token in enumerate(transcript.split())
    ]
    sidecar = {
        "language": "en",
        "duration_s": 1.0,
        "model": "nano",
        "segments": [{"start_s": 0.0, "end_s": 1.0, "text": transcript, "words": words}],
    }
    (out / "sample.json").write_text(json.dumps(sidecar), encoding="utf-8")
    root = tmp_path / tag
    root.mkdir()
    piece = root / "piece"
    piece.mkdir()
    inputs: dict[str, object] = {"audio": "sample.wav", "name": "sample", "language": "en"}
    if expect is not None:
        inputs["expect-text"] = expect
    request = _request(out, piece, inputs, {}, verb="verify", assets=[str(out / "sample.txt")])
    done, result, _calls = _invoke(root, request, tag)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    return result


def test_verify_passes_without_loading_any_model(tmp_path: Path) -> None:
    """The transcript matches its reference; no model id is even offered."""
    verdict = _transcript_case(tmp_path, "verify-pass", REFERENCE, REFERENCE)
    asset = verdict["assets"][0]
    assert asset["passed"] is True
    assert asset["metrics"]["wer"] == 0.0
    assert asset["metrics"]["words"] == len(REFERENCE.split())
    assert asset["thresholds"] == {"wer_max": WER_MAX}
    assert asset["verifier"] == VERIFIER


def test_verify_at_exactly_the_boundary_passes(tmp_path: Path) -> None:
    """One substitution in ten words is a WER of 0.10: still a pass."""
    verdict = _transcript_case(tmp_path, "verify-edge-pass", ONE_OFF, REFERENCE)
    asset = verdict["assets"][0]
    assert asset["metrics"]["wer"] == WER_AT_BOUNDARY
    assert asset["passed"] is True


def test_verify_just_over_the_boundary_fails(tmp_path: Path) -> None:
    """Two substitutions in ten words is a WER of 0.20: a fail."""
    verdict = _transcript_case(tmp_path, "verify-edge-fail", TWO_OFF, REFERENCE)
    asset = verdict["assets"][0]
    assert asset["metrics"]["wer"] == WER_OVER_BOUNDARY
    assert asset["passed"] is False


def test_verify_fails_an_empty_transcript(tmp_path: Path) -> None:
    """Nothing heard is nothing to check: the empty transcript fails."""
    verdict = _transcript_case(tmp_path, "verify-empty", "", REFERENCE)
    assert verdict["assets"][0]["passed"] is False


def test_verify_fails_a_sidecar_without_timed_words(tmp_path: Path) -> None:
    """A segment with no words carries no timing evidence: a fail."""
    out = tmp_path / "out"
    out.mkdir()
    (out / "sample.txt").write_text("hello world\n", encoding="utf-8")
    sidecar = {
        "language": "en",
        "duration_s": 1.0,
        "model": "nano",
        "segments": [{"start_s": 0.0, "end_s": 1.0, "text": "hello world", "words": []}],
    }
    (out / "sample.json").write_text(json.dumps(sidecar), encoding="utf-8")
    root = tmp_path / "no-words"
    root.mkdir()
    piece = root / "piece"
    piece.mkdir()
    request = _request(
        out,
        piece,
        {"audio": "sample.wav", "name": "sample", "language": "en"},
        {},
        verb="verify",
        assets=[str(out / "sample.txt")],
    )
    done, result, _calls = _invoke(root, request, "no-words")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert result["assets"][0]["passed"] is False


def test_verify_passes_derived_assets_that_parse(tmp_path: Path) -> None:
    """The srt and json pass when they parse to at least one cue or segment."""
    out = tmp_path / "out"
    out.mkdir()
    (out / "sample.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n", encoding="utf-8")
    (out / "sample.json").write_text(
        json.dumps(
            {
                "language": "en",
                "duration_s": 1.0,
                "model": "nano",
                "segments": [
                    {
                        "start_s": 0.0,
                        "end_s": 1.0,
                        "text": "Hi",
                        "words": [{"start_s": 0.0, "end_s": 1.0, "word": "Hi"}],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    root = tmp_path / "derived"
    root.mkdir()
    piece = root / "piece"
    piece.mkdir()
    request = _request(
        out,
        piece,
        {"audio": "sample.wav", "name": "sample", "language": "en"},
        {},
        verb="verify",
        assets=[str(out / "sample.srt"), str(out / "sample.json")],
    )
    done, result, _calls = _invoke(root, request, "derived")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert [asset["passed"] for asset in result["assets"]] == [True, True]


def test_preview_writes_the_generic_preview(tmp_path: Path) -> None:
    """Preview summarizes the transcript without copying its timed segments."""
    out = tmp_path / "out"
    out.mkdir()
    (out / "sample.txt").write_text(REFERENCE + "\n", encoding="utf-8")
    words = [
        {"start_s": round(index * 0.1, 3), "end_s": round((index + 1) * 0.1, 3), "word": token}
        for index, token in enumerate(REFERENCE.split())
    ]
    (out / "sample.json").write_text(
        json.dumps(
            {
                "language": "en",
                "duration_s": 1.0,
                "model": "nano",
                "segments": [{"start_s": 0.0, "end_s": 1.0, "text": REFERENCE, "words": words}],
            }
        ),
        encoding="utf-8",
    )
    root = tmp_path / "preview"
    root.mkdir()
    piece = root / "piece"
    piece.mkdir()
    request = _request(
        out,
        piece,
        {"audio": "sample.wav", "name": "sample", "language": "en", "expect-text": REFERENCE},
        {},
        verb="preview",
        assets=[str(out / "sample.txt")],
    )
    done, result, _calls = _invoke(root, request, "preview")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    preview = json.loads((out / "sample.txt.preview.json").read_text(encoding="utf-8"))
    assert preview["kind"] == "text"
    assert "WER 0 %" in preview["summary"]
    assert preview["fields"]["segments"] == 1
    assert preview["fields"]["words"] == len(REFERENCE.split())
    assert preview["fields"]["model"] == "nano"


def test_doctor_models_covers_the_nano_snapshot(tmp_path: Path) -> None:
    """The models check verifies the one id at its manifest byte size."""
    manifest = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
    models: dict[str, Path] = {}
    for entry in manifest["models"]:
        path = tmp_path / str(entry["id"])
        path.touch()
        with path.open("wb") as stream:
            stream.truncate(int(entry["bytes"]))
        models[str(entry["id"])] = path
    out = tmp_path / "out"
    out.mkdir()
    piece = tmp_path / "piece"
    piece.mkdir()
    request = _request(out, piece, {}, models, verb="doctor")
    done, result, _calls = _invoke(tmp_path, request, "doctor")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    checks = {check["name"]: check for check in result["checks"]}
    assert checks["models"]["ok"] is True
    assert MODEL_ID in checks["models"]["detail"]
    assert checks["imports"]["ok"] is True


def test_doctor_models_fails_when_the_snapshot_size_mismatches(tmp_path: Path) -> None:
    """A truncated snapshot fails the doctor models check and names its id."""
    manifest = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
    models: dict[str, Path] = {}
    for entry in manifest["models"]:
        path = tmp_path / str(entry["id"])
        path.touch()
        with path.open("wb") as stream:
            stream.truncate(123)
        models[str(entry["id"])] = path
    out = tmp_path / "out"
    out.mkdir()
    piece = tmp_path / "piece"
    piece.mkdir()
    request = _request(out, piece, {}, models, verb="doctor")
    done, result, _calls = _invoke(tmp_path, request, "doctor-bad")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    checks = {check["name"]: check for check in result["checks"]}
    assert checks["models"]["ok"] is False
    assert MODEL_ID in checks["models"]["detail"]


def test_the_runner_imports_nothing_cuda_and_nothing_heavy_up_top() -> None:
    """CPU-only means no CUDA import; stdlib-only top means the doctor can report."""
    source = RUNNER.read_text(encoding="utf-8")
    assert "cuda" not in source.lower()
    tree = ast.parse(source)
    light = {
        "__future__",
        "collections",
        "facet_lib",
        "facet_runner_sdk",
        "formats",
        "importlib",
        "json",
        "pathlib",
        "re",
        "struct",
        "sys",
        "tempfile",
        "time",
        "tomllib",
        "typing",
        "wave",
    }
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in light, alias.name
        elif isinstance(node, ast.ImportFrom):
            assert node.module is not None
            assert node.module.split(".")[0] in light, node.module
