"""Clone seed refusal and single-attempt synthesis tests for voicestudio.clone."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from facet_registry import facet_capability
from facetmedia.contract import FacetError
from facetmedia.schema import validate
from test_voicestudio_cycle import (
    BAD_HEARD,
    CLONE_ID,
    CLONE_PROFILES,
    PACKAGE,
    SEED,
    TEXT,
    WER_MAX,
    _backend,
    _import_runner,
    _Piece,
    _read_lines,
    _request,
    _result,
    _run_piece,
    _stub_dir,
)


def test_clone_schema_refuses_seed_as_invalid_input(tmp_path: Path) -> None:
    """Manifest validation rejects seed on voicestudio.clone as invalid_input."""
    cap = facet_capability("voicestudio.clone")
    valid_piece = {
        "voice": CLONE_ID,
        "model": "cosyvoice",
        "language": "es",
        "clip": [{"name": "intro", "text": TEXT}],
    }
    validated = validate(cap, valid_piece, tmp_path)
    assert validated["clip"] == [{"name": "intro", "text": TEXT}]

    with_seed = {
        **valid_piece,
        "clip": [{"name": "intro", "text": TEXT, "seed": SEED}],
    }
    with pytest.raises(FacetError) as caught:
        validate(cap, with_seed, tmp_path)
    assert caught.value.code == "invalid_input"
    assert "seed" in caught.value.hint


@pytest.mark.parametrize("bad_seed", [SEED, 0])
def test_clone_clip_rejects_seed_with_value_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_seed: int
) -> None:
    """Runner rejects any integer seed on cosyvoice with an explicit ValueError."""
    module = _import_runner(monkeypatch, tmp_path)
    with pytest.raises(ValueError) as caught:
        module._clips(
            {
                "model": "cosyvoice",
                "voice": CLONE_ID,
                "language": "es",
                "clip": [{"name": "intro", "text": TEXT, "seed": bad_seed}],
            }
        )
    message = str(caught.value)
    assert "cosyvoice" in message
    assert "seed" in message


def test_clone_clip_accepts_omitted_or_none_seed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Runner records seed=None on cosyvoice when seed is omitted or None."""
    module = _import_runner(monkeypatch, tmp_path)
    for clip_entry in [
        {"name": "intro", "text": TEXT},
        {"name": "intro", "text": TEXT, "seed": None},
    ]:
        clips = module._clips(
            {"model": "cosyvoice", "voice": CLONE_ID, "language": "es", "clip": [clip_entry]}
        )
        assert clips[0]["seed"] is None


def test_clone_run_subprocess_refuses_seed_before_backend(tmp_path: Path) -> None:
    """Direct runner invocation with seed on voicestudio.clone fails before HTTP."""
    out = tmp_path / "out"
    out.mkdir()
    piece = tmp_path / "piece"
    piece.mkdir()
    whisper_dir = piece / "faster-whisper-small"
    whisper_dir.mkdir()
    inputs = {
        "voice": CLONE_ID,
        "model": "cosyvoice",
        "language": "es",
        "clip": [{"name": "intro", "text": TEXT, "seed": SEED}],
    }
    medium_dir = piece / "faster-whisper-medium"
    medium_dir.mkdir()
    req = _request(
        out,
        {
            "faster-whisper-small-verify": whisper_dir,
            "faster-whisper-medium-verify": medium_dir,
        },
        inputs,
        "voicestudio.clone",
    )
    req_path = tmp_path / "run-request.json"
    res_path = tmp_path / "run-result.json"
    req_path.write_text(json.dumps(req), encoding="utf-8")
    stub_dir = _stub_dir(tmp_path)
    calls = tmp_path / "whisper-calls.jsonl"
    calls.touch()
    process, url, files = _backend(tmp_path, ["ready"], profiles=CLONE_PROFILES)
    try:
        env = {
            **os.environ,
            "PYTHONPATH": str(stub_dir),
            "FACET_SERVER_URL": url,
            "STUB_CALLS": str(calls),
            "STUB_HEARD": json.dumps([TEXT]),
        }
        done = subprocess.run(
            [
                sys.executable,
                str(PACKAGE / "runner.py"),
                "run",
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
    finally:
        process.terminate()
        process.wait(timeout=10)
    output = done.stdout + done.stderr
    assert done.returncode != 0
    assert "cosyvoice" in output
    assert "seed" in output
    assert _read_lines(files["bod"]) == []


def test_clone_run_omits_seed_from_http_body_and_records_none(tmp_path: Path) -> None:
    """voicestudio.clone omits seed from POST /v1/audio/speech and records seed=None."""
    done = _run_piece(
        tmp_path,
        ["ready"],
        [TEXT, TEXT],
        piece=_Piece(
            model="cosyvoice",
            capability="voicestudio.clone",
            voice=CLONE_ID,
            profiles=CLONE_PROFILES,
        ),
    )
    assert done.returncode == 0, done.stdout + done.stderr
    asset = _result(tmp_path / "run-result.json")["assets"][0]
    assert asset["seed"] is None
    assert asset["params"]["seed"] is None
    assert asset["properties"]["attempts"] == 1
    bodies = _read_lines(tmp_path / "stub-logs" / "bodies.jsonl")
    assert len(bodies) == 1
    assert "seed" not in bodies[0]


def test_clone_failing_wer_runs_once_without_retry(tmp_path: Path) -> None:
    """Even when WER exceeds WER_MAX, voicestudio.clone performs at most 1 attempt."""
    done = _run_piece(
        tmp_path,
        ["ready"],
        [BAD_HEARD, TEXT],
        piece=_Piece(
            model="cosyvoice",
            capability="voicestudio.clone",
            voice=CLONE_ID,
            profiles=CLONE_PROFILES,
        ),
    )
    assert done.returncode == 0, done.stdout + done.stderr
    asset = _result(tmp_path / "run-result.json")["assets"][0]
    assert asset["seed"] is None
    assert asset["params"]["seed"] is None
    assert asset["properties"]["attempts"] == 1
    assert asset["properties"]["wer"] > WER_MAX
    bodies = _read_lines(tmp_path / "stub-logs" / "bodies.jsonl")
    assert len(bodies) == 1
    assert "seed" not in bodies[0]
    assert "REGENERATE" not in done.stdout
