"""The pyannote runner verbs and the cross module, tested through stubs (no downloads)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "pyannote"
RUNNER = PACKAGE / "runner.py"
FIXTURE = PACKAGE / "examples" / "two-speaker.wav"
WHISPER = PACKAGE / "examples" / "two-speaker-whisper.json"
COHERE = PACKAGE / "examples" / "two-speaker-cohere.json"
REPO = "pyannote/speaker-diarization-community-1"
BOUNDARY_TOL_S = 0.15
PREVIEW_VERSION = 1
TWO_SPEAKERS = 2
FOUR_WORDS = 4
TWO_UTTERANCES = 2

STUB_SDK = """
import json
import sys
from pathlib import Path


def secret(name):
    raise KeyError(f"secret {name} is not set; run facet auth login pyannote")


class Request:
    def __init__(self, data):
        self.verb = str(data.get("verb", ""))
        self.depth = str(data.get("depth", "quick"))
        self.inputs = dict(data.get("inputs") or {})
        self.out_dir = Path(str(data.get("out_dir", "")))
        self.assets = [Path(str(item)) for item in data.get("assets") or []]

    @classmethod
    def from_file(cls, path):
        return cls(json.loads(Path(path).read_text()))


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

STUB_SOUNDFILE = """
import struct, wave
import numpy as np
__version__ = "0.13.1-stub"
def read(path, dtype="float64"):
    with wave.open(str(path), "rb") as w:
        ch, rate, frames = w.getnchannels(), w.getframerate(), w.readframes(w.getnframes())
    vals = struct.unpack(f"<{len(frames) // 2}h", frames) if frames else ()
    arr = np.asarray(vals, dtype=np.float64) / 32768.0
    return (arr.reshape(-1, ch) if ch > 1 else arr), rate
"""

STUB_PYANNOTE = """
class _Turn:
    def __init__(self, start, end):
        self.start = start
        self.end = end


class _Annotation:
    def __init__(self, turns):
        self._turns = turns

    def itertracks(self, yield_label=False):
        for start, end, speaker in self._turns:
            yield _Turn(start, end), None, speaker

    def __iter__(self):
        for start, end, speaker in self._turns:
            yield _Turn(start, end), speaker


class _Output:
    def __init__(self, turns):
        self.speaker_diarization = _Annotation(turns)
        self.exclusive_speaker_diarization = _Annotation(turns)

    def itertracks(self, yield_label=False):
        return self.speaker_diarization.itertracks(yield_label=yield_label)


class Pipeline:
    last_kwargs = None

    @classmethod
    def from_pretrained(cls, repo, token=None, use_auth_token=None):
        if "speaker-diarization" not in str(repo):
            raise ValueError(f"unknown repo {repo}")
        return cls()

    def __call__(self, path, **kwargs):
        type(self).last_kwargs = dict(kwargs)
        return _Output([(0.0, 1.0, "SPEAKER_00"), (1.0, 2.0, "SPEAKER_01")])
"""

STUB_PYANNOTE_SPLIT = """
class _Turn:
    def __init__(self, start, end):
        self.start = start
        self.end = end


class _Annotation:
    def __init__(self, turns):
        self._turns = turns

    def itertracks(self, yield_label=False):
        for start, end, speaker in self._turns:
            yield _Turn(start, end), None, speaker

    def __iter__(self):
        for start, end, speaker in self._turns:
            yield _Turn(start, end), speaker


class _Output:
    def __init__(self):
        self.speaker_diarization = _Annotation(
            [(0.0, 1.5, "SPEAKER_00"), (1.0, 2.0, "SPEAKER_01")]
        )
        self.exclusive_speaker_diarization = _Annotation(
            [(0.0, 1.0, "SPEAKER_00"), (1.0, 2.0, "SPEAKER_01")]
        )

    def itertracks(self, yield_label=False):
        return self.speaker_diarization.itertracks(yield_label=yield_label)


class Pipeline:
    last_kwargs = None

    @classmethod
    def from_pretrained(cls, repo, token=None, use_auth_token=None):
        if "speaker-diarization" not in str(repo):
            raise ValueError(f"unknown repo {repo}")
        return cls()

    def __call__(self, path, **kwargs):
        type(self).last_kwargs = dict(kwargs)
        return _Output()
"""

STUB_HF = """
import os
__version__ = "2.8.0-stub"


class HfApi:
    def model_info(self, repo):
        if os.environ.get("PYANNOTE_GATE_DENY") == "1":
            raise RuntimeError("403 Forbidden: gated repo access denied")
        return {"id": repo}
"""


def _load_cross() -> Any:
    spec = importlib.util.spec_from_file_location("pyannote_cross_run", PACKAGE / "cross.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _make_stub_env(
    tmp_path: Path,
    pyannote_stub: str | None = None,
    *,
    overrides: dict[str, str] | None = None,
) -> Path:
    custom = overrides or {}
    stub = tmp_path / "stub"
    stub.mkdir(parents=True, exist_ok=True)
    (stub / "facet_runner_sdk.py").write_text(custom.get("sdk", STUB_SDK), encoding="utf-8")
    facet_lib = stub / "facet_lib"
    facet_lib.mkdir(exist_ok=True)
    (facet_lib / "__init__.py").write_text("", encoding="utf-8")
    (facet_lib / "audiopreview.py").write_text(
        (ROOT / "lib" / "audiopreview.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (stub / "soundfile.py").write_text(STUB_SOUNDFILE, encoding="utf-8")
    (stub / "pyloudnorm.py").write_text('__version__ = "0.2.0-stub"\n', encoding="utf-8")
    (stub / "huggingface_hub.py").write_text(custom.get("hf", STUB_HF), encoding="utf-8")
    package = stub / "pyannote"
    package.mkdir(exist_ok=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "audio.py").write_text(
        custom.get("pyannote", pyannote_stub or STUB_PYANNOTE), encoding="utf-8"
    )
    return stub


def _run_verb(
    tmp_path: Path,
    verb: str,
    inputs: dict[str, Any],
    assets: list[Path] | None = None,
    depth: str = "quick",
    extra_env: dict[str, str] | None = None,
    overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    stub = _make_stub_env(tmp_path, overrides=overrides)
    out = tmp_path / f"out-{verb}"
    out.mkdir(exist_ok=True)
    request = tmp_path / f"{verb}.req.json"
    request.write_text(
        json.dumps(
            {
                "verb": verb,
                "depth": depth,
                "inputs": inputs,
                "out_dir": str(out),
                "assets": [str(path) for path in assets or []],
            }
        ),
        encoding="utf-8",
    )
    result = tmp_path / f"{verb}.result.json"
    env = {"PYTHONPATH": str(stub), "PATH": "/usr/bin:/bin", **(extra_env or {})}
    done = subprocess.run(
        [sys.executable, str(RUNNER), verb, "--input", str(request), "--result", str(result)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert done.returncode == 0, done.stderr
    return {"out": out, "result": json.loads(result.read_text(encoding="utf-8"))}


def _run_verb_fails(tmp_path: Path, verb: str, inputs: dict[str, Any]) -> str:
    tmp_path.mkdir(parents=True, exist_ok=True)
    stub = _make_stub_env(tmp_path)
    request = tmp_path / f"{verb}.req.json"
    request.write_text(
        json.dumps(
            {
                "verb": verb,
                "depth": "quick",
                "inputs": inputs,
                "out_dir": str(tmp_path),
                "assets": [],
            }
        ),
        encoding="utf-8",
    )
    done = subprocess.run(
        [
            sys.executable,
            str(RUNNER),
            verb,
            "--input",
            str(request),
            "--result",
            str(tmp_path / "r.json"),
        ],
        capture_output=True,
        text=True,
        check=False,
        env={"PYTHONPATH": str(stub), "PATH": "/usr/bin:/bin"},
    )
    assert done.returncode != 0
    return done.stderr


def _run_standard(tmp_path: Path) -> dict[str, Any]:
    return _run_verb(tmp_path, "run", {"audio": str(FIXTURE), "name": "two-speaker"})


def _run_exclusive(tmp_path: Path, sidecar: Path) -> dict[str, Any]:
    return _run_verb(
        tmp_path,
        "run",
        {
            "audio": str(FIXTURE),
            "name": "two-speaker-cross",
            "transcript": str(sidecar),
            "mode": "exclusive",
        },
    )


def test_cross_loads_whisper_and_cohere_words_with_optional_probability() -> None:
    cross = _load_cross()
    whisper = cross.load_transcript_words(WHISPER)
    assert [word["word"] for word in whisper] == ["hola", "mundo", "adiós", "luna"]
    assert all("probability" in word for word in whisper)
    cohere = cross.load_transcript_words(COHERE)
    assert [word["word"] for word in cohere] == ["hola", "mundo", "adiós", "luna"]
    assert all("probability" not in word for word in cohere)
    with pytest.raises(ValueError, match="not a transcript sidecar"):
        cross.load_transcript_words(PACKAGE / "package.toml")


@pytest.mark.parametrize("sidecar", [WHISPER, COHERE])
def test_cross_attributes_each_fixture_word_to_its_speaker(sidecar: Path) -> None:
    cross = _load_cross()
    segments = cross.normalize_segments(
        [
            {"start_s": 0.0, "end_s": 1.0, "speaker": "SPEAKER_00"},
            {"start_s": 1.0, "end_s": 2.0, "speaker": "SPEAKER_01"},
        ],
        True,
    )
    attributed, utterances = cross.attribute_words(segments, cross.load_transcript_words(sidecar))
    assert [word["speaker"] for word in attributed] == [
        "SPEAKER_00",
        "SPEAKER_00",
        "SPEAKER_01",
        "SPEAKER_01",
    ]
    assert [utter["speaker"] for utter in utterances] == ["SPEAKER_00", "SPEAKER_01"]


def test_exclusive_clips_overlaps_while_standard_keeps_them() -> None:
    cross = _load_cross()
    raw = [
        {"start_s": 0.0, "end_s": 1.5, "speaker": "SPEAKER_00"},
        {"start_s": 1.0, "end_s": 2.0, "speaker": "SPEAKER_01"},
    ]
    kept = cross.normalize_segments(raw, False)
    assert [(seg.start_s, seg.end_s) for seg in kept] == [(0.0, 1.5), (1.0, 2.0)]
    clipped = cross.normalize_segments(raw, True)
    assert [(seg.start_s, seg.end_s) for seg in clipped] == [(0.0, 1.0), (1.0, 2.0)]


def test_standard_run_writes_segments_rttm_and_gated_license_record(tmp_path: Path) -> None:
    ran = _run_standard(tmp_path)
    document = json.loads((ran["out"] / "two-speaker.json").read_text(encoding="utf-8"))
    assert [seg["speaker"] for seg in document["segments"]] == ["SPEAKER_00", "SPEAKER_01"]
    assert abs(document["segments"][0]["end_s"] - 1.0) <= BOUNDARY_TOL_S
    assert document["speakers"] == TWO_SPEAKERS
    assert "words" not in document and "utterances" not in document
    assert document["license"] == {
        "code": "MIT",
        "model": REPO,
        "model_spdx": "CC-BY-4.0",
        "gated": True,
    }
    lines = (ran["out"] / "two-speaker.rttm").read_text(encoding="utf-8").splitlines()
    assert len(lines) == TWO_SPEAKERS and lines[0].split()[7] == "SPEAKER_00"
    assets = ran["result"]["assets"]
    assert [asset["file"] for asset in assets] == ["two-speaker.json", "two-speaker.rttm"]
    assert all(asset["kind"] == "text" for asset in assets)
    assert all(asset["properties"]["license"] == "MIT" for asset in assets)


@pytest.mark.parametrize("sidecar", [WHISPER, COHERE])
def test_exclusive_run_attributes_every_word_through_the_declared_contract(
    tmp_path: Path, sidecar: Path
) -> None:
    ran = _run_exclusive(tmp_path, sidecar)
    document = json.loads((ran["out"] / "two-speaker-cross.json").read_text(encoding="utf-8"))
    assert len(document["words"]) == FOUR_WORDS
    assert [word["speaker"] for word in document["words"]] == [
        "SPEAKER_00",
        "SPEAKER_00",
        "SPEAKER_01",
        "SPEAKER_01",
    ]
    assert len(document["utterances"]) == TWO_UTTERANCES
    entry = _run_verb(
        tmp_path / "v",
        "verify",
        {"audio": str(FIXTURE), "transcript": str(sidecar), "mode": "exclusive"},
        assets=[ran["out"] / "two-speaker-cross.json"],
    )["result"]["assets"][0]
    assert entry["passed"] is True, entry["metrics"]
    assert entry["thresholds"] == {"boundary_tol_s": BOUNDARY_TOL_S, "min_word_attribution": 1.0}
    assert entry["metrics"]["words"] == FOUR_WORDS
    assert entry["metrics"]["word_attribution"] == 1.0
    for asset in ran["result"]["assets"]:
        assert asset["inputs"] == [str(FIXTURE), str(sidecar)]


def test_run_selects_exclusive_vs_standard_pipeline_output(tmp_path: Path) -> None:
    standard = _run_verb(
        tmp_path / "std",
        "run",
        {"audio": str(FIXTURE), "name": "split"},
        overrides={"pyannote": STUB_PYANNOTE_SPLIT},
    )
    document = json.loads((standard["out"] / "split.json").read_text(encoding="utf-8"))
    assert [(seg["start_s"], seg["end_s"]) for seg in document["segments"]] == [
        (0.0, 1.5),
        (1.0, 2.0),
    ]
    exclusive = _run_verb(
        tmp_path / "exc",
        "run",
        {
            "audio": str(FIXTURE),
            "name": "split-cross",
            "transcript": str(WHISPER),
            "mode": "exclusive",
        },
        overrides={"pyannote": STUB_PYANNOTE_SPLIT},
    )
    crossed = json.loads((exclusive["out"] / "split-cross.json").read_text(encoding="utf-8"))
    assert [(seg["start_s"], seg["end_s"]) for seg in crossed["segments"]] == [
        (0.0, 1.0),
        (1.0, 2.0),
    ]
    assert [word["speaker"] for word in crossed["words"]] == [
        "SPEAKER_00",
        "SPEAKER_00",
        "SPEAKER_01",
        "SPEAKER_01",
    ]


def test_load_transcript_words_validates_through_snapwords(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "lib"))
    snapwords = importlib.import_module("snapwords")
    calls: list[str] = []
    real = snapwords.load_words

    def recording(path: Path) -> list[dict[str, float]]:
        calls.append(str(path))
        return real(path)

    monkeypatch.setattr(snapwords, "load_words", recording)
    cross = _load_cross()
    words = cross.load_transcript_words(WHISPER)
    assert [word["word"] for word in words] == ["hola", "mundo", "adiós", "luna"]
    assert calls == [str(WHISPER)]
    expected = real(WHISPER)
    assert [(word["start_s"], word["end_s"]) for word in words] == [
        (timed["start_s"], timed["end_s"]) for timed in expected
    ]
    with pytest.raises(ValueError, match="not a transcript sidecar"):
        cross.load_transcript_words(PACKAGE / "package.toml")


def test_standard_run_refuses_a_transcript_and_exclusive_requires_one(tmp_path: Path) -> None:
    stderr = _run_verb_fails(
        tmp_path / "std",
        "run",
        {"audio": str(FIXTURE), "name": "two-speaker", "transcript": str(WHISPER)},
    )
    assert "refused in standard mode" in stderr
    stderr = _run_verb_fails(
        tmp_path / "exc",
        "run",
        {"audio": str(FIXTURE), "name": "two-speaker-cross", "mode": "exclusive"},
    )
    assert "needs a transcript sidecar" in stderr


def test_speaker_bounds_must_come_as_a_valid_pair(tmp_path: Path) -> None:
    base: dict[str, Any] = {"audio": str(FIXTURE), "name": "two-speaker"}
    stderr = _run_verb_fails(tmp_path / "one", "run", {**base, "min-speakers": 1})
    assert "together" in stderr
    stderr = _run_verb_fails(
        tmp_path / "swap", "run", {**base, "min-speakers": 3, "max-speakers": 2}
    )
    assert "above max-speakers" in stderr
    stderr = _run_verb_fails(
        tmp_path / "wide", "run", {**base, "min-speakers": 1, "max-speakers": 21}
    )
    assert "1..20" in stderr
    stderr = _run_verb_fails(
        tmp_path / "bool", "run", {**base, "min-speakers": True, "max-speakers": 2}
    )
    assert "integers" in stderr


def test_verify_rejects_a_shifted_boundary_and_reports_missing_json(tmp_path: Path) -> None:
    ran = _run_standard(tmp_path)
    json_asset = ran["out"] / "two-speaker.json"
    verdict = _run_verb(tmp_path / "ok", "verify", {"audio": str(FIXTURE)}, assets=[json_asset])[
        "result"
    ]["assets"][0]
    assert verdict["passed"] is True
    shifted = json.loads(json_asset.read_text(encoding="utf-8"))
    shifted["segments"][0]["end_s"] = 1.5
    bad = tmp_path / "shifted.json"
    bad.write_text(json.dumps(shifted), encoding="utf-8")
    entry = _run_verb(tmp_path / "bad", "verify", {"audio": str(FIXTURE)}, assets=[bad])["result"][
        "assets"
    ][0]
    assert entry["passed"] is False
    assert "end_s" in entry["metrics"]["error"]
    missing = _run_verb(tmp_path / "missing", "verify", {"audio": str(FIXTURE)})["result"][
        "assets"
    ][0]
    assert missing["file"] == "<missing>" and missing["passed"] is False


def test_exclusive_verify_needs_the_transcript_param(tmp_path: Path) -> None:
    ran = _run_exclusive(tmp_path, WHISPER)
    entry = _run_verb(
        tmp_path / "v",
        "verify",
        {"audio": str(FIXTURE), "mode": "exclusive"},
        assets=[ran["out"] / "two-speaker-cross.json"],
    )["result"]["assets"][0]
    assert entry["passed"] is False
    assert "sidecar" in entry["metrics"]["error"]


def test_preview_writes_a_generic_preview_with_word_counts(tmp_path: Path) -> None:
    ran = _run_exclusive(tmp_path, COHERE)
    json_asset = ran["out"] / "two-speaker-cross.json"
    previewed = _run_verb(
        tmp_path / "p", "preview", {"name": "two-speaker-cross"}, assets=[json_asset]
    )
    entry = previewed["result"]["assets"][0]
    assert entry == {
        "file": "two-speaker-cross.json",
        "preview": "two-speaker-cross.json.preview.json",
        "images": [],
    }
    data = json.loads((previewed["out"] / entry["preview"]).read_text(encoding="utf-8"))
    assert data["preview"] == PREVIEW_VERSION and data["kind"] == "text"
    assert data["fields"]["words"] == FOUR_WORDS and data["fields"]["license"] == "MIT"


def test_doctor_reports_imports_and_gated_access_then_cross_roundtrip(tmp_path: Path) -> None:
    quick = _run_verb(tmp_path / "q", "doctor", {})["result"]["checks"]
    assert [check["name"] for check in quick] == ["imports", "gated_access"]
    assert all(check["ok"] for check in quick)
    assert REPO in quick[1]["detail"]
    full = _run_verb(tmp_path / "f", "doctor", {}, depth="full")["result"]["checks"]
    assert [check["name"] for check in full] == ["imports", "gated_access", "cross_roundtrip"]
    assert full[2]["ok"] is True, full[2]["detail"]
    denied = _run_verb(tmp_path / "d", "doctor", {}, extra_env={"PYANNOTE_GATE_DENY": "1"})[
        "result"
    ]["checks"]
    gated = next(check for check in denied if check["name"] == "gated_access")
    assert gated["ok"] is False
    assert "huggingface.co/pyannote/speaker-diarization-community-1" in gated["detail"]
    assert "facet auth login pyannote" in gated["fix"]


def test_cross_gap_fallback_and_max_overlap_selection() -> None:
    cross = _load_cross()
    segments = cross.normalize_segments(
        [
            {"start_s": 0.0, "end_s": 1.0, "speaker": "SPEAKER_00"},
            {"start_s": 2.0, "end_s": 3.0, "speaker": "SPEAKER_01"},
        ],
        True,
    )
    words = [
        {"start_s": 1.1, "end_s": 1.2, "word": "near-first"},
        {"start_s": 1.8, "end_s": 1.9, "word": "near-second"},
    ]
    attributed, _ = cross.attribute_words(segments, words)
    assert [word["speaker"] for word in attributed] == ["SPEAKER_00", "SPEAKER_01"]
    touching = cross.normalize_segments(
        [
            {"start_s": 0.0, "end_s": 1.0, "speaker": "SPEAKER_00"},
            {"start_s": 1.0, "end_s": 2.0, "speaker": "SPEAKER_01"},
        ],
        True,
    )
    straddling, _ = cross.attribute_words(
        touching,
        [
            {"start_s": 0.4, "end_s": 1.1, "word": "mostly-first"},
            {"start_s": 0.9, "end_s": 1.6, "word": "mostly-second"},
        ],
    )
    assert [word["speaker"] for word in straddling] == ["SPEAKER_00", "SPEAKER_01"]


def test_verify_enforces_standard_and_exclusive_contract_rules(tmp_path: Path) -> None:
    std_ran = _run_standard(tmp_path / "std")
    std_json = std_ran["out"] / "two-speaker.json"
    std_with_transcript = _run_verb(
        tmp_path / "std-t",
        "verify",
        {"audio": str(FIXTURE), "transcript": str(WHISPER), "mode": "standard"},
        assets=[std_json],
    )["result"]["assets"][0]
    assert std_with_transcript["passed"] is False
    assert "refused in standard mode" in std_with_transcript["metrics"]["error"]

    malformed = tmp_path / "malformed.json"
    malformed.write_text("[]", encoding="utf-8")
    bad_shape = _run_verb(tmp_path / "bad-shape", "verify", {"audio": str(FIXTURE)}, [malformed])[
        "result"
    ]["assets"][0]
    assert bad_shape["passed"] is False

    base_doc = json.loads(std_json.read_text(encoding="utf-8"))
    collapsed = {
        **base_doc,
        "segments": [{**seg, "speaker": "SPEAKER_00"} for seg in base_doc["segments"]],
    }
    collapsed_path = tmp_path / "collapsed.json"
    collapsed_path.write_text(json.dumps(collapsed), encoding="utf-8")
    collapsed_entry = _run_verb(
        tmp_path / "col", "verify", {"audio": str(FIXTURE)}, assets=[collapsed_path]
    )["result"]["assets"][0]
    assert collapsed_entry["passed"] is False
    assert "SPEAKER_01" in collapsed_entry["metrics"]["error"]

    exc_ran = _run_exclusive(tmp_path / "exc", WHISPER)
    exc_doc = json.loads((exc_ran["out"] / "two-speaker-cross.json").read_text(encoding="utf-8"))
    mutations = [
        ("dropped", {**exc_doc, "words": exc_doc["words"][:1]}, "expected 4 attributed words"),
        (
            "bad-speaker",
            {
                **exc_doc,
                "words": [{**exc_doc["words"][0], "speaker": "SPEAKER_99"}] + exc_doc["words"][1:],
            },
            "unknown speaker",
        ),
        (
            "bad-utterances",
            {**exc_doc, "utterances": [{**exc_doc["utterances"][0], "words": ["wrong"]}]},
            "utterances do not match",
        ),
        (
            "overlap",
            {
                **exc_doc,
                "segments": [{**exc_doc["segments"][0], "end_s": 1.5}, exc_doc["segments"][1]],
            },
            "overlap",
        ),
        (
            "license",
            {**exc_doc, "license": {**exc_doc["license"], "gated": False}},
            "license gated",
        ),
    ]
    for label, payload, expected in mutations:
        bad_path = tmp_path / f"{label}.json"
        bad_path.write_text(json.dumps(payload), encoding="utf-8")
        entry = _run_verb(
            tmp_path / f"v-{label}",
            "verify",
            {"audio": str(FIXTURE), "transcript": str(WHISPER), "mode": "exclusive"},
            assets=[bad_path],
        )["result"]["assets"][0]
        assert entry["passed"] is False, label
        assert expected in entry["metrics"]["error"], (label, entry["metrics"]["error"])


def test_non_wav_input_is_decoded_once_during_run(tmp_path: Path) -> None:
    count_file = tmp_path / "ffmpeg_calls.txt"
    fake_ffmpeg = tmp_path / "fake_ffmpeg.py"
    fake_ffmpeg.write_text(
        f"""
import shutil, sys
from pathlib import Path
counter = Path({str(count_file)!r})
count = int(counter.read_text()) + 1 if counter.exists() else 1
counter.write_text(str(count))
out = Path(sys.argv[-1])
shutil.copyfile({str(FIXTURE)!r}, out)
""",
        encoding="utf-8",
    )
    wrapper = tmp_path / "ffmpeg_wrapper.sh"
    wrapper.write_text(f'#!/bin/sh\nexec {sys.executable} {fake_ffmpeg} "$@"\n', encoding="utf-8")
    wrapper.chmod(0o755)
    stub = _make_stub_env(tmp_path)
    (stub / "imageio_ffmpeg.py").write_text(
        f'__version__ = "0.6.0-stub"\ndef get_ffmpeg_exe():\n    return {str(wrapper)!r}\n',
        encoding="utf-8",
    )
    fake_mp3 = tmp_path / "input.mp3"
    fake_mp3.write_bytes(b"fake")
    out = tmp_path / "out"
    out.mkdir()
    req = tmp_path / "req.json"
    req.write_text(
        json.dumps(
            {
                "verb": "run",
                "depth": "quick",
                "inputs": {
                    "audio": str(fake_mp3),
                    "name": "decoded",
                    "min-speakers": 2,
                    "max-speakers": 2,
                },
                "out_dir": str(out),
                "assets": [],
            }
        ),
        encoding="utf-8",
    )
    res = tmp_path / "res.json"
    done = subprocess.run(
        [sys.executable, str(RUNNER), "run", "--input", str(req), "--result", str(res)],
        capture_output=True,
        text=True,
        check=False,
        env={"PYTHONPATH": str(stub), "PATH": "/usr/bin:/bin"},
    )
    assert done.returncode == 0, done.stderr
    assert int(count_file.read_text()) == 1
    asset = json.loads(res.read_text(encoding="utf-8"))["assets"][0]
    assert asset["params"]["min-speakers"] == TWO_SPEAKERS
    assert asset["params"]["max-speakers"] == TWO_SPEAKERS


def test_doctor_forwards_hf_token_and_fails_missing_token_for_gated_repo(tmp_path: Path) -> None:
    gated_hf = """
import os
from types import SimpleNamespace
__version__ = "2.8.0-stub"


class HfApi:
    def __init__(self, token=None):
        self._token = token

    def model_info(self, repo):
        if self._token and self._token != "hf_valid":
            raise RuntimeError("401 Unauthorized")
        if os.environ.get("PYANNOTE_EXPECT_TOKEN") == "1" and self._token != "hf_valid":
            raise RuntimeError("missing token")
        return SimpleNamespace(id=repo, gated="auto")
"""
    missing = _run_verb(tmp_path / "missing", "doctor", {}, overrides={"hf": gated_hf})["result"][
        "checks"
    ]
    gated = next(check for check in missing if check["name"] == "gated_access")
    assert gated["ok"] is False
    assert "hf-token" in gated["detail"]
    assert "facet auth login pyannote" in gated["fix"]

    token_sdk = STUB_SDK.replace(
        'raise KeyError(f"secret {name} is not set; run facet auth login pyannote")',
        'return "hf_valid" if name == "hf-token" else ""',
    )
    authed = _run_verb(
        tmp_path / "authed",
        "doctor",
        {},
        extra_env={"PYANNOTE_EXPECT_TOKEN": "1"},
        overrides={"sdk": token_sdk, "hf": gated_hf},
    )["result"]["checks"]
    gated_ok = next(check for check in authed if check["name"] == "gated_access")
    assert gated_ok["ok"] is True, gated_ok["detail"]
