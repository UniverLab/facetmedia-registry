"""The cohere-transcribe runner against stubs: no model, no network, no torch.

The runner is loaded in this process. Stub ``transformers``, ``torch``,
``numpy``, ``av`` and the SDK are injected into ``sys.modules`` before the
load, and restored afterwards. The stub processor and model record every call
and return scripted word times, so these cases check what the runner hands the
model, the three assets it writes in the whisper shape, the literal and clean
text handling of align, the unaligned words it reports, and the verify rules.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import sys
import traceback
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "cohere-transcribe"
RUNNER = PACKAGE / "runner.py"

#: What the stub model claims it heard, unless a case says otherwise.
HEARD = "The harbour crew tests the short-form pipeline end to end."
#: The two manifest model ids and the verifier the runs carry.
NANO_ID = "cohere-transcribe-2-nano"
LARGE_ID = "cohere-transcribe-2"
VERIFIER = "cohere-transcribe-2-nano@d99838e"
#: The pinned tool the run record must carry.
TOOL = {"name": "transformers", "version": "5.27.1"}
#: The three assets every run writes.
EXPECTED_ASSETS = 3
#: The WER on each side of the boundary for a ten-word reference.
WER_AT_BOUNDARY = 0.1
WER_OVER_BOUNDARY = 0.2
#: A ten-word reference: one substitution is exactly the WER boundary.
REFERENCE = "the harbour crew tests the short form line today twice"
ONE_OFF = "the harbour crew tests the short form line today thrice"
TWO_OFF = "the harbour crew tests the short form line now always"
#: The clean text the align cases feed the stub aligner.
MARKED_SCRIPT = "# Title\n\n*The* [harbour](https://example.org/x) `crew` _tests_ [music]\n"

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

#: A stub numpy: just the calls the runner's engine makes on the decoded clip.
STUB_NUMPY = """
float32 = "float32"


class Array(list):
    def reshape(self, *shape):
        return self

    def astype(self, dtype):
        return self


def zeros(count, dtype=None):
    return Array([0.0] * count)


def concatenate(parts):
    flat = Array()
    for part in parts:
        flat.extend(part)
    return flat
"""

#: A stub torch: only the no-grad context the engine enters.
STUB_TORCH = """
class no_grad:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False
"""

#: A stub decoder: the clip is scripted silence of a scripted length.
STUB_AV = """
import os

from numpy import Array


class _Part:
    def __init__(self, samples):
        self._samples = samples

    def to_ndarray(self):
        return Array(self._samples)


class _Resampler:
    def resample(self, frame):
        return [_Part(frame)]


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
        return [self._samples]


def AudioResampler(format=None, layout=None, rate=None):
    return _Resampler()


def open(path):
    return _Container([0.0] * int(os.environ.get("STUB_SAMPLES", "16000")))
"""

#: Stub transformers: a processor and a model that record their calls and
#: return what the environment scripts (word times, unaligned words, text).
STUB_TRANSFORMERS = """
import json
import os
from pathlib import Path

CALLS = os.environ["STUB_CALLS"]


def _record(item):
    with open(CALLS, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(item, default=str) + "\\n")


def _scripted(name, default):
    raw = os.environ.get(name)
    return default if raw is None else json.loads(raw)


class Batch(dict):
    def to(self, device, dtype=None):
        _record({"call": "to", "device": str(device), "dtype": str(dtype)})
        return self


class Processor:
    def __init__(self, path):
        self.path = path

    @classmethod
    def from_pretrained(cls, path, local_files_only=False):
        _record({"call": "load", "part": "processor", "path": str(path),
                 "local_files_only": local_files_only})
        return cls(path)

    def apply_transcription_request(self, audio, language, transcript_mode="verbatim"):
        _record({"call": "request", "language": language, "mode": transcript_mode})
        return Batch(input_features="features", attention_mask="mask",
                     audio_chunk_index=[(0, None)])

    def __call__(self, audio=None, return_tensors=None):
        _record({"call": "features"})
        return Batch(input_features="features", attention_mask="mask",
                     audio_chunk_index=[(0, None)])

    def decode(self, sequences, skip_special_tokens=True, audio_chunk_index=None):
        return [HEARD_TEXT]

    def align_word_timestamps(self, transcriptions, logits, mask, language=None,
                              audio_chunk_index=None):
        single = isinstance(transcriptions, str)
        texts = [transcriptions] if single else list(transcriptions)
        _record({"call": "align", "texts": texts, "language": language})
        result = {
            "text": texts[0],
            "chunks": _scripted("STUB_CHUNKS", _heard_chunks()),
            "unaligned_words": _scripted("STUB_UNALIGNED", []),
            "alignment_error": os.environ.get("STUB_ALIGN_ERROR") or None,
        }
        return result if single else [result]


class _Config:
    class alignment_head_config:
        word_timestamp_layer = 3
        word_boundary_layer = 5


class Model:
    config = _Config()
    device = "cpu"
    dtype = "float32"

    def __init__(self, path):
        self.path = path
        self.model = self

    @classmethod
    def from_pretrained(cls, path, local_files_only=False, dtype=None):
        _record({"call": "load", "part": "model", "path": str(path),
                 "local_files_only": local_files_only, "dtype": str(dtype)})
        return cls(path)

    def to(self, device):
        _record({"call": "model_to", "device": str(device)})
        return self

    def eval(self):
        return self

    def encoder(self, features, attention_mask=None, output_hidden_states=None):
        _record({"call": "encoder", "layers": list(output_hidden_states or [])})
        return "encoded"

    def get_alignment_logits(self, encoded, features, mask=None):
        return "alignment"

    def generate(self, **kwargs):
        _record({"call": "generate", "keys": sorted(kwargs),
                 "decoding": {k: kwargs.get(k) for k in ("do_sample", "num_beams")}})
        return type("Out", (), {"sequences": "sequences", "alignment_logits": "alignment"})()


HEARD_TEXT = os.environ.get("STUB_HEARD", "x")


def _heard_chunks():
    # One word every half second, the words of what the stub heard.
    return [
        {"text": word, "timestamp": [index * 0.5, index * 0.5 + 0.4]}
        for index, word in enumerate(HEARD_TEXT.split())
    ]


class AutoProcessor(Processor):
    pass


class AutoModelForSpeechSeq2Seq(Model):
    pass
"""


#: The stub modules the runner and engine import, injected by name.
STUB_MODULES = {
    "numpy": STUB_NUMPY,
    "torch": STUB_TORCH,
    "transformers": STUB_TRANSFORMERS,
    "av": STUB_AV,
    "facet_runner_sdk": STUB_SDK,
}
#: Every module name the stubbed load touches, so each case restores them.
INJECTED = [*STUB_MODULES, "facet_lib", "facet_lib.textnorm", "cohere_runner"]


class _Done(NamedTuple):
    """One runner verb's outcome: its exit status and the error text, if any."""

    returncode: int
    stderr: str


def _load_stub(folder: Path, name: str, source: str) -> ModuleType:
    """Write one stub module's source and load it into ``sys.modules``."""
    path = folder / f"{name}.py"
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _load_facet_lib() -> None:
    """The real ``lib/textnorm.py`` under the ``facet_lib`` package name."""
    spec = importlib.util.spec_from_file_location(
        "facet_lib.textnorm", ROOT / "lib" / "textnorm.py"
    )
    assert spec is not None and spec.loader is not None
    textnorm = importlib.util.module_from_spec(spec)
    sys.modules["facet_lib.textnorm"] = textnorm
    spec.loader.exec_module(textnorm)
    package = ModuleType("facet_lib")
    package.textnorm = textnorm  # type: ignore[attr-defined]
    sys.modules["facet_lib"] = package


def _load_runner() -> ModuleType:
    """The package's runner.py, loaded as a module; importing it runs nothing."""
    spec = importlib.util.spec_from_file_location("cohere_runner", RUNNER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["cohere_runner"] = module
    spec.loader.exec_module(module)
    return module


@contextlib.contextmanager
def _stubbed_runner(
    tmp_path: Path, calls: Path, extra_env: dict[str, str] | None
) -> Iterator[ModuleType]:
    """The runner module, loaded with its heavy imports faked in ``sys.modules``."""
    folder = tmp_path / "stub"
    folder.mkdir(exist_ok=True)
    env = {
        "STUB_CALLS": str(calls),
        "STUB_HEARD": HEARD,
        "STUB_SAMPLES": "16000",
        **(extra_env or {}),
    }
    saved = {name: sys.modules.get(name) for name in INJECTED}
    with mock.patch.dict(os.environ, env):
        try:
            for name, source in STUB_MODULES.items():
                _load_stub(folder, name, source)
            _load_facet_lib()
            yield _load_runner()
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module


def _request(
    out: Path,
    piece: Path,
    inputs: dict[str, object],
    model_ids: list[str],
    verb: str = "run",
    depth: str = "quick",
    assets: list[str] | None = None,
) -> dict[str, Any]:
    models = {}
    for model_id in model_ids:
        path = out.parent / "models" / model_id
        path.mkdir(parents=True, exist_ok=True)
        models[model_id] = str(path)
    return {
        "protocol": 1,
        "verb": verb,
        "capability": "cohere-transcribe.transcribe",
        "depth": depth,
        "inputs": inputs,
        "out_dir": str(out),
        "piece_dir": str(piece),
        "models": models,
        "assets": assets or [],
    }


def _invoke(
    tmp_path: Path, request: dict[str, Any], tag: str, extra_env: dict[str, str] | None = None
) -> tuple[_Done, dict[str, Any] | None, Path]:
    """One runner verb, in-process over the injected stubs."""
    request_path = tmp_path / f"{tag}-request.json"
    result_path = tmp_path / f"{tag}-result.json"
    calls_path = tmp_path / f"{tag}-calls.jsonl"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    calls_path.touch()
    argv = [str(request["verb"]), "--input", str(request_path), "--result", str(result_path)]
    with _stubbed_runner(tmp_path, calls_path, extra_env) as module:
        done = _execute(module, argv)
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else None
    return done, result, calls_path


def _execute(module: ModuleType, argv: list[str]) -> _Done:
    """Run the verb; a raised error is the failing outcome the cases inspect."""
    try:
        code = module.runner.run(argv)
    except Exception:
        return _Done(1, traceback.format_exc())
    return _Done(code, "")


def _calls(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _run(
    tmp_path: Path,
    inputs: dict[str, object],
    tag: str,
    extra_env: dict[str, str] | None = None,
    model_ids: list[str] | None = None,
) -> tuple[_Done, dict[str, Any] | None, list[dict[str, Any]], Path]:
    """One ``run`` verb in-process; returns the output folder too."""
    out = tmp_path / f"{tag}-out"
    out.mkdir()
    piece = tmp_path / "piece"
    piece.mkdir(exist_ok=True)
    request = _request(out, piece, inputs, model_ids or [NANO_ID])
    done, result, calls_path = _invoke(tmp_path, request, tag, extra_env)
    return done, result, _calls(calls_path), out


def _verify(
    tmp_path: Path, assets: list[Path], tag: str, inputs: dict[str, object]
) -> dict[str, Any]:
    """The verify verb over written assets; the result must exist."""
    request = _request(
        tmp_path, tmp_path, inputs, [NANO_ID], verb="verify", assets=[str(a) for a in assets]
    )
    done, result, _ = _invoke(tmp_path, request, tag)
    assert done.returncode == 0, done.stderr
    assert result is not None
    return result


def _transcribe_inputs(**extra: object) -> dict[str, object]:
    """The reference piece's transcribe fields, with whatever the case adds."""
    return {"audio": "sample.wav", "name": "sample", "language": "en", **extra}


def _align_inputs(**extra: object) -> dict[str, object]:
    """An align piece's fields, with whatever the case adds."""
    return {"audio": "sample.wav", "name": "sample", "language": "en", "text": HEARD, **extra}


def _sidecar(out: Path) -> dict[str, Any]:
    return json.loads((out / "sample.json").read_text(encoding="utf-8"))


def _assert_three_assets(out: Path) -> None:
    for suffix in (".txt", ".srt", ".json"):
        assert (out / f"sample{suffix}").exists(), suffix


# --- transcribe -------------------------------------------------------------


def test_transcribe_writes_the_three_whisper_shaped_assets(tmp_path: Path) -> None:
    done, result, _calls_, out = _run(tmp_path, _transcribe_inputs(), "shape")
    assert done.returncode == 0, done.stderr
    assert result is not None
    assert len(result["assets"]) == EXPECTED_ASSETS
    assert result["tool"] == TOOL
    _assert_three_assets(out)
    sidecar = _sidecar(out)
    assert set(sidecar) >= {"language", "language_probability", "duration_s", "model", "segments"}
    assert sidecar["language"] == "en"
    assert sidecar["language_probability"] is None
    assert sidecar["model"] == NANO_ID
    assert sidecar["device"] == "cpu"
    assert "unaligned_words" not in sidecar
    first = sidecar["segments"][0]["words"][0]
    assert first == {"start_s": 0.0, "end_s": 0.4, "word": "The"}
    assert "avg_logprob" not in sidecar["segments"][0]
    assert (out / "sample.txt").read_text(encoding="utf-8") == f"{HEARD}\n"


def test_transcribe_passes_the_mode_and_auto_as_none(tmp_path: Path) -> None:
    _done, _result, calls, _out = _run(
        tmp_path, _transcribe_inputs(language="auto", mode="verbatim"), "auto"
    )
    request = next(call for call in calls if call.get("call") == "request")
    assert request == {"call": "request", "language": None, "mode": "verbatim"}


def test_auto_leaves_the_sidecar_language_null(tmp_path: Path) -> None:
    _done, _result, _calls_, out = _run(tmp_path, _transcribe_inputs(language="auto"), "auto-lang")
    assert _sidecar(out)["language"] is None


def test_auto_joins_unspaced_text_when_the_decoded_text_is_chinese(tmp_path: Path) -> None:
    chunks = json.dumps(
        [{"text": "你", "timestamp": [0.0, 0.4]}, {"text": "好", "timestamp": [0.5, 0.9]}]
    )
    _done, _result, _calls_, out = _run(
        tmp_path,
        _transcribe_inputs(language="auto"),
        "auto-zh",
        {"STUB_HEARD": "你好", "STUB_CHUNKS": chunks},
    )
    assert _sidecar(out)["segments"][0]["text"] == "你好"
    assert (out / "sample.txt").read_text(encoding="utf-8") == "你好\n"


def test_a_named_language_is_recorded_in_the_sidecar(tmp_path: Path) -> None:
    _done, _result, _calls_, out = _run(tmp_path, _transcribe_inputs(language="de"), "named-lang")
    assert _sidecar(out)["language"] == "de"


def test_transcribe_decodes_greedily_with_alignment_logits(tmp_path: Path) -> None:
    _done, _result, calls, _out = _run(tmp_path, _transcribe_inputs(), "generate")
    generate = next(call for call in calls if call.get("call") == "generate")
    assert "return_alignment_logits" in generate["keys"]
    assert "audio_chunk_index" in generate["keys"]
    assert generate["decoding"] == {"do_sample": False, "num_beams": 1}


def test_model_input_selects_the_large_model_id(tmp_path: Path) -> None:
    done, _result, calls, _out = _run(
        tmp_path, _transcribe_inputs(model="large"), "large", model_ids=[NANO_ID, LARGE_ID]
    )
    assert done.returncode == 0, done.stderr
    loads = [call for call in calls if call.get("part") == "model"]
    assert loads, calls
    assert loads[0]["path"].endswith(LARGE_ID)
    assert loads[0]["local_files_only"] is True
    assert loads[0]["dtype"] == "float32"


def test_the_default_model_is_nano(tmp_path: Path) -> None:
    _done, _result, calls, _out = _run(tmp_path, _transcribe_inputs(), "nano")
    loads = [call for call in calls if call.get("part") == "model"]
    assert loads[0]["path"].endswith(NANO_ID)


def test_transcribe_verify_passes_at_the_wer_boundary(tmp_path: Path) -> None:
    _done, _result, _calls_, out = _run(
        tmp_path, _transcribe_inputs(**{"expect-text": REFERENCE}), "wer", {"STUB_HEARD": ONE_OFF}
    )
    verdict = _verify(
        tmp_path, [out / "sample.txt"], "wer-v", _transcribe_inputs(**{"expect-text": REFERENCE})
    )
    assert verdict["assets"][0]["metrics"]["wer"] == WER_AT_BOUNDARY
    assert verdict["assets"][0]["passed"] is True


def test_transcribe_verify_fails_above_the_wer_boundary(tmp_path: Path) -> None:
    _done, _result, _calls_, out = _run(
        tmp_path, _transcribe_inputs(**{"expect-text": REFERENCE}), "wer2", {"STUB_HEARD": TWO_OFF}
    )
    verdict = _verify(
        tmp_path, [out / "sample.txt"], "wer2-v", _transcribe_inputs(**{"expect-text": REFERENCE})
    )
    assert verdict["assets"][0]["metrics"]["wer"] == WER_OVER_BOUNDARY
    assert verdict["assets"][0]["passed"] is False
    assert verdict["assets"][0]["thresholds"] == {"wer_max": 0.10}
    assert verdict["assets"][0]["verifier"] == VERIFIER


def test_transcribe_verify_fails_without_timed_words(tmp_path: Path) -> None:
    _done, _result, _calls_, out = _run(
        tmp_path, _transcribe_inputs(), "silent", {"STUB_CHUNKS": "[]"}
    )
    verdict = _verify(tmp_path, [out / "sample.txt"], "silent-v", _transcribe_inputs())
    assert verdict["assets"][0]["passed"] is False


# --- align ------------------------------------------------------------------


def test_align_writes_the_three_assets_with_unaligned_words(tmp_path: Path) -> None:
    unaligned = json.dumps([{"text": "end", "index": 2}])
    done, _result, _calls_, out = _run(
        tmp_path, _align_inputs(), "align", {"STUB_UNALIGNED": unaligned}
    )
    assert done.returncode == 0, done.stderr
    _assert_three_assets(out)
    sidecar = _sidecar(out)
    assert sidecar["unaligned_words"] == [
        {"word": "end", "alignment_error": "the word could not be timed"}
    ]
    assert sidecar["device"] == "cpu"
    assert sidecar["model"] == NANO_ID


def test_align_literal_keeps_the_marks_and_only_collapses_whitespace(tmp_path: Path) -> None:
    _done, _result, calls, _out = _run(
        tmp_path, _align_inputs(text="  # Title\n\n*The*   crew  "), "literal"
    )
    align = next(call for call in calls if call.get("call") == "align")
    assert align["texts"] == ["# Title *The* crew"]
    assert align["language"] == "en"


def test_align_clean_drops_marks_links_and_blank_lines(tmp_path: Path) -> None:
    _done, _result, calls, _out = _run(
        tmp_path, _align_inputs(text=MARKED_SCRIPT, mode="clean"), "clean"
    )
    align = next(call for call in calls if call.get("call") == "align")
    assert align["texts"] == ["Title The harbour crew tests music"]


def test_align_rejects_auto_as_a_language(tmp_path: Path) -> None:
    done, result, _calls_, _out = _run(tmp_path, _align_inputs(language="auto"), "auto-align")
    assert done.returncode != 0
    assert result is None


def test_align_verify_fails_when_a_word_is_unaligned(tmp_path: Path) -> None:
    unaligned = json.dumps([{"text": "end", "index": 2}])
    _done, _result, _calls_, out = _run(
        tmp_path, _align_inputs(), "unal", {"STUB_UNALIGNED": unaligned}
    )
    verdict = _verify(tmp_path, [out / "sample.txt"], "unal-v", _align_inputs())
    assert verdict["assets"][0]["passed"] is False
    assert verdict["assets"][0]["metrics"]["unaligned"] == 1


def test_align_verify_passes_and_reports_the_aligned_share(tmp_path: Path) -> None:
    _done, _result, _calls_, out = _run(tmp_path, _align_inputs(), "ok")
    verdict = _verify(tmp_path, [out / "sample.txt"], "ok-v", _align_inputs())
    assert verdict["assets"][0]["passed"] is True
    assert verdict["assets"][0]["metrics"]["aligned_share"] == 1.0


def test_align_verify_fails_when_times_run_backwards(tmp_path: Path) -> None:
    backwards = json.dumps(
        [{"text": "The", "timestamp": [1.0, 1.4]}, {"text": "harbour", "timestamp": [0.5, 1.1]}]
    )
    _done, _result, _calls_, out = _run(
        tmp_path, _align_inputs(), "back", {"STUB_CHUNKS": backwards}
    )
    verdict = _verify(tmp_path, [out / "sample.txt"], "back-v", _align_inputs())
    assert verdict["assets"][0]["passed"] is False


def test_the_encoder_runs_without_decoding_for_align(tmp_path: Path) -> None:
    _done, _result, calls, _out = _run(tmp_path, _align_inputs(), "enc")
    encoder = next(call for call in calls if call.get("call") == "encoder")
    assert encoder["layers"] == [4, 6]
    assert not any(call.get("call") == "generate" for call in calls)


# --- doctor -----------------------------------------------------------------


def test_doctor_quick_names_the_imports_and_the_models(tmp_path: Path) -> None:
    out = tmp_path / "doctor-out"
    out.mkdir()
    request = _request(out, tmp_path, {}, [NANO_ID, LARGE_ID], verb="doctor")
    done, result, _ = _invoke(tmp_path, request, "doctor")
    assert done.returncode == 0, done.stderr
    assert result is not None
    names = [check["name"] for check in result["checks"]]
    assert names == ["imports", "models"]
