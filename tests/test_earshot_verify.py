"""The earshot verify verdicts: loudness, peak and the silence path.

A cue the normaliser levelled passes, a cue measured against a louder
target fails, and a digital-silence WAV fails with a reason instead of a
crash. The suite builds on the ``earshot_stub`` harness, so it needs
neither soundfile nor pyloudnorm installed.
"""

from __future__ import annotations

import json
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

import earshot_stub
import numpy

PACKAGE = Path(__file__).resolve().parents[1] / "packages" / "earshot"


def _raw_run(
    stub: Path, payload: dict[str, Any], tmp_path: Path, tag: str
) -> tuple[int, str, dict[str, Any]]:
    """One verb without asserting the exit code; returns code, output, result."""
    env = earshot_stub.environment(stub)
    input_path = tmp_path / f"{tag}-request.json"
    result_path = tmp_path / f"{tag}-result.json"
    input_path.write_text(json.dumps(payload), encoding="utf-8")
    done = subprocess.run(
        [
            sys.executable,
            str(PACKAGE / "runner.py"),
            str(payload.get("verb", "verify")),
            "--input",
            str(input_path),
            "--result",
            str(result_path),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    result: dict[str, Any] = {}
    if result_path.exists():
        result = json.loads(result_path.read_text(encoding="utf-8"))
    return done.returncode, done.stdout + done.stderr, result


def _rendered_cue(tmp_path: Path, stub: Path, tag: str) -> Path:
    """One cue rendered through the stubs; asserts the run itself passes."""
    out = tmp_path / f"verify-out-{tag}"
    out.mkdir(exist_ok=True)
    result, _ = earshot_stub.call(
        stub,
        "run",
        earshot_stub.request("run", out, tmp_path, earshot_stub.inputs()),
        tmp_path,
        earshot_stub.environment(stub),
        f"render-{tag}",
    )
    assert result["assets"][0]["file"] == f"{earshot_stub.NAME}.wav"
    return out / f"{earshot_stub.NAME}.wav"


def test_levelled_cue_passes_its_target(tmp_path: Path) -> None:
    stub = earshot_stub.stub_dir(tmp_path)
    clip = _rendered_cue(tmp_path, stub, "pass")
    code, output, result = _raw_run(
        stub,
        earshot_stub.request("verify", clip.parent, tmp_path, earshot_stub.inputs(), (clip,)),
        tmp_path,
        "pass",
    )
    assert code == 0, output
    entry = result["assets"][0]
    assert entry["passed"] is True
    assert abs(entry["metrics"]["lufs"] - earshot_stub.TARGET_LUFS) <= earshot_stub.LUFS_TOL
    assert entry["metrics"]["peak_dbfs"] <= -1.0
    assert entry["metrics"]["target_lufs"] == earshot_stub.TARGET_LUFS


def test_louder_target_fails_with_a_reason(tmp_path: Path) -> None:
    stub = earshot_stub.stub_dir(tmp_path)
    clip = _rendered_cue(tmp_path, stub, "fail")
    code, output, result = _raw_run(
        stub,
        earshot_stub.request(
            "verify",
            clip.parent,
            tmp_path,
            earshot_stub.inputs(**{"target-lufs": -10.0}),
            (clip,),
        ),
        tmp_path,
        "fail",
    )
    assert code == 0, output
    entry = result["assets"][0]
    assert entry["passed"] is False
    assert "reason" in entry["metrics"]
    assert "±1.0" in entry["metrics"]["reason"]


def test_silence_fails_instead_of_crashing(tmp_path: Path) -> None:
    stub = earshot_stub.stub_dir(tmp_path)
    out = tmp_path / "silence-out"
    out.mkdir()
    silent = out / "silent.wav"
    pcm = (numpy.zeros(int(48000 * earshot_stub.SECONDS)) * 32767.0).astype("<i2")
    with wave.open(str(silent), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(48000)
        writer.writeframes(pcm.tobytes())
    code, output, result = _raw_run(
        stub,
        earshot_stub.request(
            "verify", out, tmp_path, earshot_stub.inputs(**{"name": "silent"}), (silent,)
        ),
        tmp_path,
        "silent",
    )
    assert code == 0, output
    entry = result["assets"][0]
    assert entry["file"] == "silent.wav"
    assert entry["passed"] is False
    assert "reason" in entry["metrics"]


def test_unknown_asset_name_is_an_error(tmp_path: Path) -> None:
    stub = earshot_stub.stub_dir(tmp_path)
    clip = _rendered_cue(tmp_path, stub, "known")
    stranger = clip.parent / "stranger.wav"
    stranger.write_bytes(clip.read_bytes())
    code, output, _ = _raw_run(
        stub,
        earshot_stub.request("verify", clip.parent, tmp_path, earshot_stub.inputs(), (stranger,)),
        tmp_path,
        "stranger",
    )
    assert code != 0
    assert "no cue named 'stranger'" in output
