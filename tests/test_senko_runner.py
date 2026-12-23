"""The senko diarizer and runner verbs, tested through a stubbed runner SDK (no downloads)."""

from __future__ import annotations

import importlib.util
import json
import math
import struct
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

import numpy
import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "senko"
RUNNER = PACKAGE / "runner.py"
FIXTURE = PACKAGE / "examples" / "two-speaker.wav"
RATE = 16000
BOUNDARY_TOL_S = 0.15
SEGMENT_END_S = 1.0
TOTAL_S = 2.0
TWO_SPEAKERS = 2
PREVIEW_VERSION = 1
GAP_FRAMES = 20
LONG_GAP_FRAMES = 20
SHORT_GAP_FRAMES = 3
JOINED_FRAMES = 43

STUB_SDK = """
import json
import sys
from pathlib import Path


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


def _load_diarize() -> Any:
    spec = importlib.util.spec_from_file_location("senko_diarize_test", PACKAGE / "diarize.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _make_stub_env(tmp_path: Path) -> Path:
    stub = tmp_path / "stub"
    stub.mkdir(parents=True, exist_ok=True)
    (stub / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    facet_lib = stub / "facet_lib"
    facet_lib.mkdir(exist_ok=True)
    (facet_lib / "__init__.py").write_text("", encoding="utf-8")
    (facet_lib / "audiopreview.py").write_text(
        (ROOT / "lib" / "audiopreview.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (stub / "soundfile.py").write_text(STUB_SOUNDFILE, encoding="utf-8")
    (stub / "pyloudnorm.py").write_text('__version__ = "0.2.0-stub"\n', encoding="utf-8")
    return stub


def _write_tones(path: Path, parts: list[tuple[float, list[float]]]) -> None:
    """Write mono 16-bit WAV: each part is (seconds, frequencies mixed at equal level)."""
    frames = bytearray()
    for seconds, freqs in parts:
        for i in range(int(RATE * seconds)):
            t = i / RATE
            value = sum(0.5 / len(freqs) * math.sin(2.0 * math.pi * f * t) for f in freqs)
            frames.extend(struct.pack("<h", round(value * 32767)))
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(RATE)
        writer.writeframes(bytes(frames))


def _run_verb(
    tmp_path: Path,
    verb: str,
    inputs: dict[str, Any],
    assets: list[Path] | None = None,
    depth: str = "quick",
) -> dict[str, Any]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    stub = _make_stub_env(tmp_path)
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
    env = {"PYTHONPATH": str(stub), "PATH": "/usr/bin:/bin"}
    done = subprocess.run(
        [sys.executable, str(RUNNER), verb, "--input", str(request), "--result", str(result)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert done.returncode == 0, done.stderr
    return {"out": out, "result": json.loads(result.read_text(encoding="utf-8"))}


def _run_two_speakers(tmp_path: Path) -> dict[str, Any]:
    return _run_verb(tmp_path, "run", {"audio": str(FIXTURE), "name": "two-speaker"})


def test_two_speaker_fixture_gives_two_labelled_segments_at_the_boundary(tmp_path: Path) -> None:
    ran = _run_two_speakers(tmp_path)
    document = json.loads((ran["out"] / "two-speaker.json").read_text(encoding="utf-8"))
    segments = document["segments"]
    assert [seg["speaker"] for seg in segments] == ["SPEAKER_00", "SPEAKER_01"]
    assert [seg["overlap"] for seg in segments] == [False, False]
    assert abs(segments[0]["start_s"] - 0.0) <= BOUNDARY_TOL_S
    assert abs(segments[0]["end_s"] - SEGMENT_END_S) <= BOUNDARY_TOL_S
    assert abs(segments[1]["start_s"] - SEGMENT_END_S) <= BOUNDARY_TOL_S
    assert abs(segments[1]["end_s"] - TOTAL_S) <= BOUNDARY_TOL_S
    assert document["speakers"] == TWO_SPEAKERS
    assert document["license"] == "MIT"


def test_rttm_lines_match_the_json_segments(tmp_path: Path) -> None:
    ran = _run_two_speakers(tmp_path)
    document = json.loads((ran["out"] / "two-speaker.json").read_text(encoding="utf-8"))
    lines = (ran["out"] / "two-speaker.rttm").read_text(encoding="utf-8").splitlines()
    assert len(lines) == len(document["segments"]) == TWO_SPEAKERS
    for line, seg in zip(lines, document["segments"], strict=True):
        fields = line.split()
        assert fields[0] == "SPEAKER" and fields[1] == "two-speaker" and fields[2] == "1"
        assert float(fields[3]) == pytest.approx(seg["start_s"], abs=1e-3)
        assert float(fields[4]) == pytest.approx(seg["end_s"] - seg["start_s"], abs=1e-3)
        assert fields[7] == seg["speaker"]


def test_run_emits_json_and_rttm_text_assets_with_mit(tmp_path: Path) -> None:
    ran = _run_two_speakers(tmp_path)
    assets = ran["result"]["assets"]
    assert [asset["file"] for asset in assets] == ["two-speaker.json", "two-speaker.rttm"]
    assert all(asset["kind"] == "text" for asset in assets)
    assert all(asset["properties"]["license"] == "MIT" for asset in assets)


def test_mixed_speech_is_one_overlap_segment_never_split(tmp_path: Path) -> None:
    mixed = tmp_path / "mixed.wav"
    _write_tones(mixed, [(TOTAL_S, [440.0, 660.0])])
    ran = _run_verb(tmp_path, "run", {"audio": str(mixed), "name": "mixed"})
    document = json.loads((ran["out"] / "mixed.json").read_text(encoding="utf-8"))
    assert len(document["segments"]) == 1
    only = document["segments"][0]
    assert only["overlap"] is True
    assert only["speaker"] == "MIXED"
    assert document["overlap_segments"] == 1
    assert document["speakers"] == 0


def test_verify_passes_the_fixture_run_and_rejects_a_shifted_boundary(tmp_path: Path) -> None:
    ran = _run_two_speakers(tmp_path)
    json_asset = ran["out"] / "two-speaker.json"
    verdict = _run_verb(tmp_path / "ok", "verify", {"audio": str(FIXTURE)}, assets=[json_asset])[
        "result"
    ]["assets"][0]
    assert verdict["passed"] is True
    assert verdict["thresholds"] == {"boundary_tol_s": BOUNDARY_TOL_S}

    shifted = json.loads(json_asset.read_text(encoding="utf-8"))
    shifted["segments"][0]["end_s"] = SEGMENT_END_S + 0.5
    bad = tmp_path / "shifted.json"
    bad.write_text(json.dumps(shifted), encoding="utf-8")
    failed = _run_verb(tmp_path / "bad", "verify", {"audio": str(FIXTURE)}, assets=[bad])
    entry = failed["result"]["assets"][0]
    assert entry["passed"] is False
    assert "end_s" in entry["metrics"]["error"]


def test_verify_rejects_overlap_only_output_as_fewer_than_two_speakers(tmp_path: Path) -> None:
    mixed = tmp_path / "mixed.wav"
    _write_tones(mixed, [(TOTAL_S, [440.0, 660.0])])
    ran = _run_verb(tmp_path, "run", {"audio": str(mixed), "name": "mixed"})
    entry = _run_verb(
        tmp_path / "v",
        "verify",
        {"audio": str(mixed)},
        assets=[ran["out"] / "mixed.json"],
    )["result"]["assets"][0]
    assert entry["passed"] is False
    assert "at least 2 speakers" in entry["metrics"]["error"]


def test_verify_without_a_json_asset_reports_missing(tmp_path: Path) -> None:
    entry = _run_verb(tmp_path, "verify", {"audio": str(FIXTURE)})["result"]["assets"][0]
    assert entry["file"] == "<missing>"
    assert entry["passed"] is False


def test_preview_writes_a_generic_preview_per_json(tmp_path: Path) -> None:
    ran = _run_two_speakers(tmp_path)
    json_asset = ran["out"] / "two-speaker.json"
    previewed = _run_verb(tmp_path / "p", "preview", {"name": "two-speaker"}, assets=[json_asset])
    entry = previewed["result"]["assets"][0]
    assert entry == {
        "file": "two-speaker.json",
        "preview": "two-speaker.json.preview.json",
        "images": [],
    }
    data = json.loads((previewed["out"] / entry["preview"]).read_text(encoding="utf-8"))
    assert data["preview"] == PREVIEW_VERSION and data["kind"] == "text"
    assert data["fields"]["speakers"] == TWO_SPEAKERS
    assert data["fields"]["license"] == "MIT"


def test_doctor_quick_checks_imports_and_full_diarizes_a_tone(tmp_path: Path) -> None:
    quick = _run_verb(tmp_path / "q", "doctor", {})["result"]["checks"]
    assert [check["name"] for check in quick] == ["imports"]
    assert quick[0]["ok"] is True
    full = _run_verb(tmp_path / "f", "doctor", {}, depth="full")["result"]["checks"]
    assert [check["name"] for check in full] == ["imports", "roundtrip"]
    assert full[1]["ok"] is True, full[1]["detail"]


def test_label_rules_split_speakers_only_on_pitch_change() -> None:
    diarize = _load_diarize()
    time = [i / RATE for i in range(int(RATE * TOTAL_S))]
    tone = [0.5 * math.sin(2.0 * math.pi * (440.0 if t < 1.0 else 660.0) * t) for t in time]
    segments = diarize.diarize(numpy.asarray(tone), RATE)
    assert [seg.speaker for seg in segments] == ["SPEAKER_00", "SPEAKER_01"]
    assert [round(seg.start_s, 3) for seg in segments] == [0.0, 1.0]


def test_silence_and_blips_yield_no_segments() -> None:
    diarize = _load_diarize()
    assert diarize.diarize(numpy.zeros(RATE), RATE) == []
    blip = numpy.zeros(RATE)
    blip[: RATE // 10] = 0.5 * numpy.sin(numpy.arange(RATE // 10) * 0.2)
    assert diarize.diarize(blip, RATE) == []


def test_gap_bridging_joins_one_speaker_across_a_short_pause() -> None:
    diarize = _load_diarize()
    labels = [0] * 20 + [diarize.SILENT] * 3 + [0] * 20
    segments = diarize.merge_segments(labels, diarize.FRAME_S)
    assert len(segments) == 1
    assert segments[0].start_s == 0.0
    assert segments[0].end_s == pytest.approx(43 * diarize.FRAME_S)
    long_gap = [0] * 20 + [diarize.SILENT] * 20 + [0] * 20
    assert len(diarize.merge_segments(long_gap, diarize.FRAME_S)) == TWO_SPEAKERS


def test_frame_energy_handles_empty_and_partial_frames() -> None:
    diarize = _load_diarize()
    assert diarize.frame_energy(numpy.zeros(10), RATE).size == 0
    assert (
        diarize.frame_energy(numpy.ones(RATE // 50 * TWO_SPEAKERS + 5), RATE).size == TWO_SPEAKERS
    )
