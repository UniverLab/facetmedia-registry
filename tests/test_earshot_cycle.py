"""The earshot run/verify/preview/doctor cycle, with no network and no GPU.

The test stands in for the package environment: it runs ``runner.py`` as a
subprocess against the ``earshot_stub`` harness (a stub
``facet_runner_sdk`` and a stub ``facet_lib.audiopreview``), so the cycle
needs neither soundfile nor pyloudnorm installed. The offline test
additionally installs a ``sitecustomize`` that turns every socket
creation into a loud failure: the run still passes, which proves the
runner makes no network calls.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import earshot_stub

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "earshot"
PREVIEW_SCHEMA: dict[str, Any] = json.loads(
    (ROOT / "schemas" / "preview" / "audio.schema.json").read_text(encoding="utf-8")
)


def _run_cycle(
    tmp_path: Path, overrides: dict[str, object] | None = None, tag: str = "cycle"
) -> tuple[dict[str, Any], str, Path]:
    """One run against the stubs: result, stdout and out dir."""
    stub = earshot_stub.stub_dir(tmp_path)
    out = tmp_path / f"out-{tag}"
    out.mkdir(exist_ok=True)
    env = earshot_stub.environment(stub)
    result, printed = earshot_stub.call(
        stub,
        "run",
        earshot_stub.request("run", out, tmp_path, earshot_stub.inputs(**(overrides or {}))),
        tmp_path,
        env,
        tag,
    )
    return result, printed, out


def test_the_cycle_renders_normalises_and_records(tmp_path: Path) -> None:
    result, printed, out = _run_cycle(tmp_path)
    asset = result["assets"][0]
    assert asset["file"] == f"{earshot_stub.NAME}.wav"
    assert (asset["kind"], asset["mime"]) == ("audio", "audio/wav")
    assert asset["params"] == {
        "description": earshot_stub.DESCRIPTION,
        "seconds": earshot_stub.SECONDS,
        "name": earshot_stub.NAME,
        "target-lufs": earshot_stub.TARGET_LUFS,
        "seed": earshot_stub.DEFAULT_SEED,
    }
    assert asset["seed"] == earshot_stub.DEFAULT_SEED
    properties = asset["properties"]
    assert properties["sample_rate_hz"] == earshot_stub.RATE_HZ
    assert abs(properties["duration_s"] - earshot_stub.SECONDS) <= earshot_stub.DURATION_TOL_S
    assert abs(properties["lufs"] - earshot_stub.TARGET_LUFS) <= earshot_stub.FLOAT_TOL
    assert properties["peak_dbfs"] <= -1.0
    assert properties["family"] == "ambience"
    assert (out / f"{earshot_stub.NAME}.wav").is_file()
    assert f"{earshot_stub.NAME}.wav ok" in printed
    assert result["tool"]["name"] == earshot_stub.TOOL_NAME


def test_same_seed_renders_same_bytes_other_inputs_differ(tmp_path: Path) -> None:
    _result, _printed, first = _run_cycle(tmp_path, tag="first")
    _result, _printed, second = _run_cycle(tmp_path, tag="second")
    assert (first / f"{earshot_stub.NAME}.wav").read_bytes() == (
        second / f"{earshot_stub.NAME}.wav"
    ).read_bytes()
    _result, _printed, third = _run_cycle(
        tmp_path, {"seed": earshot_stub.OVERRIDE_SEED}, tag="third"
    )
    assert (first / f"{earshot_stub.NAME}.wav").read_bytes() != (
        third / f"{earshot_stub.NAME}.wav"
    ).read_bytes()
    _result, _printed, fourth = _run_cycle(
        tmp_path, {"description": "A bright brass bell struck once"}, tag="fourth"
    )
    assert (first / f"{earshot_stub.NAME}.wav").read_bytes() != (
        fourth / f"{earshot_stub.NAME}.wav"
    ).read_bytes()


def test_offline_mode_blocks_sockets_and_keeps_bytes(tmp_path: Path) -> None:
    stub = earshot_stub.stub_dir(tmp_path, offline=True)
    out = tmp_path / "out-offline"
    out.mkdir()
    env = earshot_stub.environment(stub, {"EARSHOT_OFFLINE": "1"})
    result, _ = earshot_stub.call(
        stub,
        "run",
        earshot_stub.request("run", out, tmp_path, earshot_stub.inputs()),
        tmp_path,
        env,
        "offline",
    )
    assert result["assets"][0]["file"] == f"{earshot_stub.NAME}.wav"
    _result, _printed, plain = _run_cycle(tmp_path, tag="plain")
    assert (out / f"{earshot_stub.NAME}.wav").read_bytes() == (
        plain / f"{earshot_stub.NAME}.wav"
    ).read_bytes()


def test_offline_shim_itself_blocks_sockets(tmp_path: Path) -> None:
    """The ``EARSHOT_OFFLINE=1`` shim raises on socket use, with no render.

    The cycle test above proves the synth makes no network calls; this one
    pins the enforcement itself: delete ``_check_offline`` (or stop calling
    it) and the ``on`` probe exits nonzero. It loads the runner module with
    its ``runner.main()`` entry stripped, so no CLI dispatch runs.
    """
    script = tmp_path / "offline_probe.py"
    script.write_text(
        "import socket\n"
        'expect = __import__("sys").argv[1] == "on"\n'
        f'source = open({str(PACKAGE / "runner.py")!r}, encoding="utf-8").read()\n'
        'marker = "\\nrunner.main()"\n'
        'assert marker in source, "runner entry point moved"\n'
        'namespace = {"__name__": "offline_probe"}\n'
        f'exec(compile(source.replace(marker, "\\n"), {str(PACKAGE / "runner.py")!r},'
        ' "exec"), namespace)\n'
        'blocked = namespace["_check_offline"]()\n'
        "assert blocked is expect, blocked\n"
        "if expect:\n"
        "    for operation in (socket.socket, socket.create_connection):\n"
        "        try:\n"
        "            operation()\n"
        "        except RuntimeError as exc:\n"
        '            assert "EARSHOT_OFFLINE=1" in str(exc), exc\n'
        "        else:\n"
        '            raise AssertionError("socket not blocked under EARSHOT_OFFLINE=1")\n'
        'print("probe ok")\n',
        encoding="utf-8",
    )
    stub = earshot_stub.stub_dir(tmp_path)
    for tag, expect in (("shim-on", True), ("shim-off", False)):
        env = earshot_stub.environment(stub)
        if expect:
            env["EARSHOT_OFFLINE"] = "1"
        else:
            env.pop("EARSHOT_OFFLINE", None)
        done = subprocess.run(
            [sys.executable, str(script), "on" if expect else "off"],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert done.returncode == 0, tag + done.stdout + done.stderr
        assert "probe ok" in done.stdout, tag


def test_verify_and_preview_read_the_rendered_cue(tmp_path: Path) -> None:
    _result, _printed, out = _run_cycle(tmp_path)
    stub = earshot_stub.stub_dir(tmp_path)
    env = earshot_stub.environment(stub)
    clip = out / f"{earshot_stub.NAME}.wav"

    verdict, _ = earshot_stub.call(
        stub,
        "verify",
        earshot_stub.request("verify", out, tmp_path, earshot_stub.inputs(), (clip,)),
        tmp_path,
        env,
        "verify",
    )
    passed = verdict["assets"][0]
    assert passed["passed"] is True
    assert passed["thresholds"] == {"lufs_tol": earshot_stub.LUFS_TOL, "peak_cap_dbfs": -1.0}
    assert passed["verifier"] == "audiopreview"
    assert abs(passed["metrics"]["lufs"] - earshot_stub.TARGET_LUFS) <= earshot_stub.FLOAT_TOL
    assert "peak_limited" in passed["metrics"]

    louder, _ = earshot_stub.call(
        stub,
        "verify",
        earshot_stub.request(
            "verify", out, tmp_path, earshot_stub.inputs(**{"target-lufs": -10.0}), (clip,)
        ),
        tmp_path,
        env,
        "louder",
    )
    assert louder["assets"][0]["passed"] is False

    earshot_stub.call(
        stub,
        "preview",
        earshot_stub.request("preview", out, tmp_path, earshot_stub.inputs(), (clip,)),
        tmp_path,
        env,
        "preview",
    )
    data = json.loads((out / f"{earshot_stub.NAME}.wav.preview.json").read_text(encoding="utf-8"))
    assert earshot_stub.missing_required(data, PREVIEW_SCHEMA) == []
    assert set(data) == set(PREVIEW_SCHEMA["required"])
    assert data["kind"] == "audio"
    assert data["loudness"]["target_lufs"] == earshot_stub.TARGET_LUFS
    assert len(data["waveform"]["max"]) == earshot_stub.WAVEFORM_BINS


def test_bad_inputs_are_refused(tmp_path: Path) -> None:
    stub = earshot_stub.stub_dir(tmp_path)
    env = earshot_stub.environment(stub)
    out = tmp_path / "out-bad"
    out.mkdir()
    cases = (
        ("zero", earshot_stub.inputs(**{"seconds": 0})),
        ("long", earshot_stub.inputs(**{"seconds": earshot_stub.MAX_SECONDS + 1})),
        ("blank", earshot_stub.inputs(**{"description": "  "})),
    )
    for tag, given in cases:
        payload = earshot_stub.request("run", out, tmp_path, given)
        input_path = tmp_path / f"{tag}-request.json"
        result_path = tmp_path / f"{tag}-result.json"
        input_path.write_text(json.dumps(payload), encoding="utf-8")
        done = subprocess.run(
            [
                sys.executable,
                str(PACKAGE / "runner.py"),
                "run",
                "--input",
                str(input_path),
                "--result",
                str(result_path),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert done.returncode != 0, tag
        assert not result_path.exists(), tag


def test_doctor_checks_offline_imports_and_render(tmp_path: Path) -> None:
    stub = earshot_stub.stub_dir(tmp_path)
    out = tmp_path / "out-doctor"
    out.mkdir()
    env = earshot_stub.environment(stub, {"EARSHOT_OFFLINE": "1"})
    for depth in ("quick", "full"):
        report, _ = earshot_stub.call(
            stub,
            "doctor",
            earshot_stub.request("doctor", out, tmp_path, {}, depth=depth),
            tmp_path,
            env,
            f"doctor-{depth}",
        )
        checks = {check["name"]: check for check in report["checks"]}
        assert set(checks) == {"offline", "imports", "render"}
        assert all(check["ok"] for check in report["checks"])
        assert "blocked" in checks["offline"]["detail"]
