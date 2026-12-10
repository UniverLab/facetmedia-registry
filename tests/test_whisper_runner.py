"""The whisper runner against a stub SDK and a stub faster-whisper, no model.

The runner is a subprocess of the host ``python`` with a stub
``facet_runner_sdk`` on ``PYTHONPATH`` (the pull-time surface the real one
copies in) and a stub ``faster_whisper`` that records every ``transcribe``
call and returns scripted segments. The registry's own ``lib/textnorm.py`` is
copied into the stub ``facet_lib``. No model, no network, no GPU: these cases
check the arguments the runner hands the model, which is exactly where the
glossary lives.

What a person must be able to read from this file: a piece's ``glossary``
reaches the model as its ``initial_prompt``; a piece without one leaves the
prompt empty rather than inventing one; a glossary over 400 characters is a
plain ``ValueError`` that facet reports as ``runner_failed`` instead of being
silently truncated into the prompt window; and the run record keeps the
glossary used beside the other params.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "whisper"
RUNNER = PACKAGE / "runner.py"

#: The glossary this lab's transcripts keep misspelling without one.
GLOSSARY = "UniverLab, facetMedia, Canopy, ComfyUI."
#: The manifest's bound, mirrored here so the test states what it enforces.
GLOSSARY_LIMIT = 400
#: A glossary of 401 characters: one over the limit, so it must be refused.
TOO_LONG = "UniverLab " * 41
#: The manifest's fixed decode setup, mirrored so the call is fully asserted.
BEAM_SIZE = 5
SEGMENT_TEXT = " En UniverLab hablamos de Canopy."
#: The piece's ``model`` values mapped to the manifest ids they load.
MODEL_IDS = {
    "small": "faster-whisper-small-transcribe",
    "medium": "faster-whisper-medium-transcribe",
    "large-v3": "faster-whisper-large-v3-transcribe",
}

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

#: A stub faster-whisper: each load and each transcribe is recorded verbatim,
#: so the test reads the kwargs the runner actually passed.
STUB_WHISPER = """
import json
import os

CALLS = os.environ["STUB_CALLS"]
HEARD = os.environ.get("STUB_HEARD", "En UniverLab hablamos de Canopy.")


def _record(item):
    with open(CALLS, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(item) + "\\n")


class _Word:
    def __init__(self, start, end, word, probability):
        self.start = start
        self.end = end
        self.word = word
        self.probability = probability


class _Segment:
    def __init__(self, text):
        self.start = 0.0
        self.end = 1.5
        self.text = text
        self.avg_logprob = -0.2
        self.no_speech_prob = 0.01
        self.words = [_Word(0.0, 0.4, " " + text.split()[0], 0.99)]


class _Info:
    def __init__(self, language):
        self.language = language or "es"
        self.language_probability = 0.98
        self.duration = 1.5


class WhisperModel:
    def __init__(self, path, device="cpu", compute_type="int8"):
        _record({"call": "load", "path": path, "device": device,
                 "compute_type": compute_type})

    def transcribe(self, path, language=None, beam_size=None, vad_filter=False,
                   word_timestamps=False, initial_prompt=None):
        _record({"call": "transcribe", "path": path, "language": language,
                 "beam_size": beam_size, "vad_filter": vad_filter,
                 "word_timestamps": word_timestamps,
                 "initial_prompt": initial_prompt})
        return [_Segment(HEARD)], _Info(language)
"""


def _stub_dir(tmp_path: Path) -> Path:
    """The PYTHONPATH stub: SDK, faster-whisper and facet_lib with textnorm."""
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
        "capability": "whisper.transcribe",
        "depth": depth,
        "inputs": inputs,
        "out_dir": str(out),
        "piece_dir": str(piece),
        "models": {model_id: str(path) for model_id, path in models.items()},
        "assets": assets or [],
    }


def _invoke(
    tmp_path: Path, request: dict[str, Any], tag: str
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None, Path]:
    """One runner verb as a subprocess over the stub environment."""
    stub_dir = _stub_dir(tmp_path)
    request_path = tmp_path / f"{tag}-request.json"
    result_path = tmp_path / f"{tag}-result.json"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    env = {
        **os.environ,
        "PYTHONPATH": str(stub_dir),
        "STUB_CALLS": str(tmp_path / f"{tag}-whisper-calls.jsonl"),
        "STUB_HEARD": SEGMENT_TEXT,
    }
    (tmp_path / f"{tag}-whisper-calls.jsonl").touch()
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
    return done, result, tmp_path / f"{tag}-whisper-calls.jsonl"


def _model_dirs(tmp_path: Path) -> dict[str, Path]:
    """One directory per manifest model id; the stub never reads their content."""
    models = {}
    for model_id in MODEL_IDS.values():
        path = tmp_path / model_id
        path.mkdir()
        models[model_id] = path
    return models


def _run(
    tmp_path: Path, inputs: dict[str, object], tag: str
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None, list[dict[str, Any]]]:
    """One ``run`` verb as a subprocess over the stub environment."""
    out = tmp_path / "out"
    out.mkdir()
    piece = tmp_path / "piece"
    piece.mkdir()
    audio = out / "laboratorio.flac"
    audio.write_bytes(b"fLaC" + b"\x00" * 16)
    request = _request(out, piece, inputs, _model_dirs(tmp_path))
    done, result, calls_path = _invoke(tmp_path, request, tag)
    lines = [
        json.loads(line) for line in calls_path.read_text(encoding="utf-8").splitlines() if line
    ]
    return done, result, lines


def _transcriptions(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [call for call in calls if call.get("call") == "transcribe"]


def _inputs(**extra: object) -> dict[str, object]:
    """The reference piece's fields, with whatever the case adds."""
    return {
        "audio": "laboratorio.flac",
        "name": "laboratorio",
        "language": "es",
        **extra,
    }


def test_the_glossary_reaches_the_model_as_its_initial_prompt(tmp_path: Path) -> None:
    """The piece's glossary is the model's ``initial_prompt``, nothing else."""
    done, result, calls = _run(tmp_path, _inputs(glossary=GLOSSARY), "glossary")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    heard = _transcriptions(calls)
    assert len(heard) == 1
    assert heard[0]["initial_prompt"] == GLOSSARY
    assert heard[0]["language"] == "es"
    assert heard[0]["vad_filter"] is True
    assert heard[0]["word_timestamps"] is True


def test_a_piece_without_a_glossary_passes_no_prompt(tmp_path: Path) -> None:
    """Absent glossary: the call is exactly as before it existed."""
    done, result, calls = _run(tmp_path, _inputs(), "no-glossary")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    heard = _transcriptions(calls)
    assert len(heard) == 1
    assert heard[0]["initial_prompt"] is None
    assert heard[0]["beam_size"] == BEAM_SIZE


def test_a_blank_glossary_passes_no_prompt(tmp_path: Path) -> None:
    """Whitespace is not a glossary: it must not become the prompt."""
    done, result, calls = _run(tmp_path, _inputs(glossary="   "), "blank-glossary")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert _transcriptions(calls)[0]["initial_prompt"] is None
    assert "glossary" not in result["assets"][0]["params"]


def test_the_record_keeps_the_glossary_used(tmp_path: Path) -> None:
    """The params carry the glossary beside the audio, the language and the name."""
    done, result, calls = _run(tmp_path, _inputs(glossary=f"  {GLOSSARY}  "), "record")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    params = result["assets"][0]["params"]
    assert params["glossary"] == GLOSSARY
    assert params["audio"] == "laboratorio.flac"
    assert params["language"] == "es"
    assert params["name"] == "laboratorio"
    assert _transcriptions(calls)[0]["initial_prompt"] == GLOSSARY


def test_a_glossary_over_the_limit_fails_the_run(tmp_path: Path) -> None:
    """401 characters is refused, not truncated; the model is never loaded."""
    assert len(TOO_LONG) > GLOSSARY_LIMIT
    done, result, calls = _run(tmp_path, _inputs(glossary=" " + TOO_LONG), "too-long")
    assert done.returncode != 0
    assert result is None
    assert "glossary" in done.stderr
    assert str(GLOSSARY_LIMIT) in done.stderr
    assert calls == []


def test_a_glossary_exactly_at_the_limit_is_accepted(tmp_path: Path) -> None:
    """400 characters fit the prompt window: the bound is inclusive."""
    at_limit = "U" * GLOSSARY_LIMIT
    done, result, calls = _run(tmp_path, _inputs(glossary=at_limit), "at-limit")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert _transcriptions(calls)[0]["initial_prompt"] == at_limit
    assert result["assets"][0]["params"]["glossary"] == at_limit


def _loads(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [call for call in calls if call.get("call") == "load"]


def _sidecar(tmp_path: Path) -> dict[str, Any]:
    return json.loads((tmp_path / "out" / "laboratorio.json").read_text(encoding="utf-8"))


def _preview(tmp_path: Path, inputs: dict[str, object], tag: str) -> dict[str, Any]:
    """The preview verb over the transcript a ``_run`` just wrote."""
    root = tmp_path / tag
    root.mkdir()
    piece = root / "piece"
    piece.mkdir()
    out = tmp_path / "out"
    request = _request(
        out,
        piece,
        inputs,
        _model_dirs(root),
        verb="preview",
        assets=[str(out / "laboratorio.txt")],
    )
    done, _result, _calls = _invoke(root, request, tag)
    assert done.returncode == 0, done.stdout + done.stderr
    return json.loads((out / "laboratorio.txt.preview.json").read_text(encoding="utf-8"))


def _verify(tmp_path: Path, inputs: dict[str, object], tag: str) -> dict[str, Any]:
    """The verify verb over the transcript a ``_run`` just wrote."""
    root = tmp_path / tag
    root.mkdir()
    piece = root / "piece"
    piece.mkdir()
    out = tmp_path / "out"
    request = _request(
        out,
        piece,
        inputs,
        _model_dirs(root),
        verb="verify",
        assets=[str(out / "laboratorio.txt")],
    )
    done, result, _calls = _invoke(root, request, tag)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    return result


def test_the_default_model_is_small_and_the_record_says_so(tmp_path: Path) -> None:
    """No ``model`` input: small loads on cpu/int8 and every record names it."""
    done, result, calls = _run(tmp_path, _inputs(), "default-model")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    loads = _loads(calls)
    assert len(loads) == 1
    assert loads[0]["path"].endswith(MODEL_IDS["small"])
    assert loads[0]["device"] == "cpu"
    assert loads[0]["compute_type"] == "int8"
    asset = result["assets"][0]
    assert asset["params"]["model"] == "small"
    assert asset["properties"]["model"] == "small"
    assert _sidecar(tmp_path)["model"] == "small"
    assert _verify(tmp_path, _inputs(), "verify-default")["assets"][0]["metrics"]["model"] == (
        "small"
    )
    assert _preview(tmp_path, _inputs(), "preview-default")["fields"]["model"] == "small"


def test_model_medium_loads_the_medium_snapshot(tmp_path: Path) -> None:
    """``model = "medium"`` resolves to the medium manifest id, still cpu/int8."""
    done, result, calls = _run(tmp_path, _inputs(model="medium"), "medium")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    loads = _loads(calls)
    assert len(loads) == 1
    assert loads[0]["path"].endswith(MODEL_IDS["medium"])
    assert loads[0]["device"] == "cpu"
    assert loads[0]["compute_type"] == "int8"
    asset = result["assets"][0]
    assert asset["params"]["model"] == "medium"
    assert asset["properties"]["model"] == "medium"
    assert _sidecar(tmp_path)["model"] == "medium"
    assert (
        _verify(tmp_path, _inputs(model="medium"), "verify-medium")["assets"][0]["metrics"]["model"]
        == "medium"
    )
    assert _preview(tmp_path, _inputs(model="medium"), "preview-medium")["fields"]["model"] == (
        "medium"
    )


def test_model_large_v3_loads_the_large_snapshot(tmp_path: Path) -> None:
    """``model = "large-v3"`` resolves to the large-v3 manifest id."""
    done, result, calls = _run(tmp_path, _inputs(model="large-v3"), "large-v3")
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    loads = _loads(calls)
    assert len(loads) == 1
    assert loads[0]["path"].endswith(MODEL_IDS["large-v3"])
    assert loads[0]["device"] == "cpu"
    assert loads[0]["compute_type"] == "int8"
    asset = result["assets"][0]
    assert asset["params"]["model"] == "large-v3"
    assert asset["properties"]["model"] == "large-v3"
    assert _sidecar(tmp_path)["model"] == "large-v3"
    assert (
        _verify(tmp_path, _inputs(model="large-v3"), "verify-large-v3")["assets"][0]["metrics"][
            "model"
        ]
        == "large-v3"
    )
    assert (
        _preview(tmp_path, _inputs(model="large-v3"), "preview-large-v3")["fields"]["model"]
        == "large-v3"
    )


def test_verify_and_preview_default_legacy_sidecar_model_to_small(tmp_path: Path) -> None:
    """A sidecar written before ``model`` existed is attributed to ``small``."""
    out = tmp_path / "out"
    out.mkdir()
    (out / "laboratorio.txt").write_text("En UniverLab hablamos de Canopy.\n", encoding="utf-8")
    legacy_sidecar = {
        "language": "es",
        "language_probability": 0.98,
        "duration_s": 1.5,
        "segments": [
            {
                "start_s": 0.0,
                "end_s": 1.5,
                "text": "En UniverLab hablamos de Canopy.",
                "avg_logprob": -0.2,
                "no_speech_prob": 0.01,
                "words": [{"start_s": 0.0, "end_s": 0.4, "word": "En", "probability": 0.99}],
            }
        ],
    }
    (out / "laboratorio.json").write_text(json.dumps(legacy_sidecar), encoding="utf-8")
    verdict = _verify(tmp_path, _inputs(), "verify-legacy")
    assert verdict["assets"][0]["passed"] is True
    assert verdict["assets"][0]["metrics"]["model"] == "small"
    assert _preview(tmp_path, _inputs(), "preview-legacy")["fields"]["model"] == "small"


def test_an_unknown_model_fails_before_the_model_loads(tmp_path: Path) -> None:
    """A value outside the enum is a hard error; faster-whisper is never touched."""
    done, result, calls = _run(tmp_path, _inputs(model="enormous"), "bad-model")
    assert done.returncode != 0
    assert result is None
    assert calls == []


def test_doctor_models_covers_every_manifest_model(tmp_path: Path) -> None:
    """The models check verifies all three ids at their manifest byte sizes."""
    manifest = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
    models: dict[str, Path] = {}
    for entry in manifest["models"]:
        path = tmp_path / str(entry["id"])
        path.touch()
        os.truncate(path, int(entry["bytes"]))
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
    for model_id in MODEL_IDS.values():
        assert model_id in checks["models"]["detail"]


def test_doctor_models_fails_when_a_model_size_mismatches(tmp_path: Path) -> None:
    """A truncated larger model fails the doctor models check and names its id."""
    manifest = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
    models: dict[str, Path] = {}
    for entry in manifest["models"]:
        path = tmp_path / str(entry["id"])
        path.touch()
        size = 123 if entry["id"] == MODEL_IDS["large-v3"] else int(entry["bytes"])
        os.truncate(path, size)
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
    assert MODEL_IDS["large-v3"] in checks["models"]["detail"]
