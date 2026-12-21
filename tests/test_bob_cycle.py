"""The bob cycle with a fixture pipe and no binary download.

An executable copy of ``tests/bob_stub.py`` stands in for the pinned
engine, so ``run`` feeds the fixture pipe through the experimental gate,
lint and both renders; ``verify`` passes every shipped file through the
geometric ``--json`` checks with no Blender import; ``preview`` shapes the
still into the ``cad`` preview document. The fail-shut paths travel the same
verbs: a lint error or a missing still or animation fails ``run``, a missing
binary fails before the engine is touched, and preview refuses anything but
the still. A test that passed with the gate bypassed or the formats removed
would fail here, because the flag and every asset are asserted present.
"""

from __future__ import annotations

import importlib.util
import os
import stat
import sys
import types
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _stub_sdk() -> None:
    sdk = types.ModuleType("facet_runner_sdk")

    class _Runner:
        def verb(self, _name: str):
            return lambda function: function

        def main(self) -> None:
            return None

    sdk.Runner = _Runner  # type: ignore[attr-defined]

    class _Request:
        def __init__(self, **fields: Any) -> None:
            self.__dict__.update(fields)

    sdk.Request = _Request  # type: ignore[attr-defined]
    sys.modules["facet_runner_sdk"] = sdk


_stub_sdk()
runner = _load("bob_cycle_runner", "packages/bob/runner.py")

PIPE = "bracket = box(60, 40, 5)\n"
INPUTS = {
    "script": "still.pipe",
    "name": "still",
    "experimental": True,
    "frames": 24,
    "format": "gif",
}
#: Every format one gif run ships, in asset order.
FORMATS = ("png", "gif")


@pytest.fixture()
def linux(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner.platform, "system", lambda: "Linux")
    monkeypatch.setattr(runner.platform, "machine", lambda: "x86_64")


@pytest.fixture()
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, linux: None) -> Path:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    binary = bindir / "bob"
    binary.write_bytes((ROOT / "tests" / "bob_stub.py").read_bytes())
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.delenv("BOB_EXE", raising=False)
    (tmp_path / "piece").mkdir()
    (tmp_path / "piece" / "still.pipe").write_text(PIPE, encoding="utf-8")
    return binary


def _request(tmp_path: Path, inputs: dict[str, Any] | None = None, **fields: Any):
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    base: dict[str, Any] = {
        "capability": "bob.render",
        "inputs": dict(inputs) if inputs is not None else dict(INPUTS),
        "out_dir": out,
        "piece_dir": tmp_path / "piece",
        "assets": [],
        "depth": "quick",
    }
    base.update(fields)
    return runner.Request(**base)


@pytest.fixture()
def ran(tmp_path: Path, engine: Path) -> dict[str, Any]:
    del engine
    return runner.run(_request(tmp_path))


def test_run_ships_the_still_and_the_animation(ran: dict[str, Any], tmp_path: Path) -> None:
    assert ran["tool"] == {"name": "bob", "version": "0.1.0"}
    assert [asset["file"] for asset in ran["assets"]] == ["still.png", "still.gif"]
    assert [asset["mime"] for asset in ran["assets"]] == ["image/png", "image/gif"]
    assert all(asset["kind"] == "cad" for asset in ran["assets"])
    assert all((tmp_path / "out" / asset["file"]).is_file() for asset in ran["assets"])
    assert all(asset["seed"] is None for asset in ran["assets"])
    assert all(
        asset["inputs"] == [str(tmp_path / "piece" / "still.pipe")] for asset in ran["assets"]
    )
    assert ran["assets"][0]["properties"]["volume_mm3"] == pytest.approx(11834.07)
    assert ran["assets"][0]["properties"]["frames"] == INPUTS["frames"]


def test_run_with_y4m_ships_the_y4m_animation(tmp_path: Path, engine: Path) -> None:
    del engine
    inputs = dict(INPUTS, **{"format": "y4m"})
    result = runner.run(_request(tmp_path, inputs))
    assert [asset["file"] for asset in result["assets"]] == ["still.png", "still.y4m"]
    assert [asset["mime"] for asset in result["assets"]] == ["image/png", "video/yuv4mpeg"]


def test_verify_passes_every_shipped_file(ran: dict[str, Any], tmp_path: Path) -> None:
    del ran
    out = tmp_path / "out"
    assets = [out / f"still.{ext}" for ext in FORMATS]
    result = runner.verify(_request(tmp_path, assets=assets))
    assert [verdict["file"] for verdict in result["assets"]] == [path.name for path in assets]
    assert all(verdict["passed"] for verdict in result["assets"])
    assert all(verdict["verifier"] == "bob" for verdict in result["assets"])


def test_verify_fails_a_corrupt_animation(ran: dict[str, Any], tmp_path: Path) -> None:
    del ran
    out = tmp_path / "out"
    (out / "still.gif").write_bytes(b"not a gif at all")
    result = runner.verify(_request(tmp_path, assets=[out / "still.gif"]))
    assert result["assets"][0]["passed"] is False


def test_verify_refuses_an_unknown_file_type(ran: dict[str, Any], tmp_path: Path) -> None:
    del ran
    out = tmp_path / "out"
    strange = out / "still.txt"
    strange.write_text("nope", encoding="utf-8")
    result = runner.verify(_request(tmp_path, assets=[strange]))
    assert result["assets"][0]["passed"] is False


def test_preview_shapes_the_still(ran: dict[str, Any], tmp_path: Path) -> None:
    del ran
    out = tmp_path / "out"
    result = runner.preview(_request(tmp_path, assets=[out / "still.png"]))
    assert result["assets"][0]["file"] == "still.png"
    assert result["assets"][0]["images"] == ["still.png"]
    assert (out / result["assets"][0]["preview"]).is_file()


def test_preview_refuses_anything_but_the_still(tmp_path: Path, engine: Path) -> None:
    del engine
    (tmp_path / "out").mkdir(exist_ok=True)
    with pytest.raises(ValueError, match="experimental"):
        runner.preview(_request(tmp_path, assets=[tmp_path / "out" / "still.gif"]))


def test_lint_errors_fail_the_run(tmp_path: Path, engine: Path) -> None:
    del engine
    (tmp_path / "piece" / "still.pipe").write_text(PIPE + "__LINT_ERROR__\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="experimental"):
        runner.run(_request(tmp_path))


def test_a_missing_still_fails_the_run(tmp_path: Path, engine: Path) -> None:
    del engine
    (tmp_path / "piece" / "still.pipe").write_text(PIPE + "__SKIP_STILL__\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="experimental"):
        runner.run(_request(tmp_path))


def test_a_missing_animation_fails_the_run(tmp_path: Path, engine: Path) -> None:
    del engine
    (tmp_path / "piece" / "still.pipe").write_text(PIPE + "__SKIP_ANIM__\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="experimental"):
        runner.run(_request(tmp_path))


def test_a_bad_format_is_refused_before_the_engine(tmp_path: Path, engine: Path) -> None:
    del engine
    with pytest.raises(ValueError, match="experimental"):
        runner.run(_request(tmp_path, dict(INPUTS, **{"format": "mp4"})))


def test_bad_frames_are_refused_before_the_engine(tmp_path: Path, engine: Path) -> None:
    del engine
    with pytest.raises(ValueError, match="experimental"):
        runner.run(_request(tmp_path, dict(INPUTS, **{"frames": 0})))


def test_a_missing_binary_fails_before_any_asset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, linux: None
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("BOB_EXE", raising=False)
    (tmp_path / "piece").mkdir(exist_ok=True)
    (tmp_path / "piece" / "still.pipe").write_text(PIPE, encoding="utf-8")
    with pytest.raises(RuntimeError, match="experimental"):
        runner.run(_request(tmp_path))


def test_an_unknown_capability_is_refused(tmp_path: Path, engine: Path) -> None:
    del engine
    with pytest.raises(ValueError, match="experimental"):
        runner.run(_request(tmp_path, dict(INPUTS), capability="bob.other"))


def test_doctor_quick_probes_the_pinned_release(tmp_path: Path, engine: Path) -> None:
    del engine
    result = runner.doctor(_request(tmp_path, depth="quick"))
    assert result["checks"] == [
        {
            "name": "experimental",
            "ok": True,
            "detail": "bob is experimental and Linux x86_64 only: pass experimental=true to opt in",
            "fix": "",
        },
        {
            "name": "platform",
            "ok": True,
            "detail": "Linux x86_64 answers the experimental bob gate",
            "fix": "",
        },
        {
            "name": "bob",
            "ok": True,
            "detail": "bob 0.1.0 answers --version (experimental)",
            "fix": "",
        },
    ]


def test_doctor_full_lints_a_box(tmp_path: Path, engine: Path) -> None:
    del engine
    result = runner.doctor(_request(tmp_path, depth="full"))
    assert [check["name"] for check in result["checks"]] == [
        "experimental",
        "platform",
        "bob",
        "lint",
    ]
    assert all(check["ok"] for check in result["checks"])


def test_doctor_without_a_binary_names_the_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, linux: None
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("BOB_EXE", raising=False)
    result = runner.doctor(_request(tmp_path, depth="full"))
    bob = next(check for check in result["checks"] if check["name"] == "bob")
    assert bob["ok"] is False
    assert bob["fix"] == "facet pull bob (experimental)"
