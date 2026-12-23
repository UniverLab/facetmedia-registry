"""The bob experimental gate: refused by default, Linux x86_64 only.

Every path that resolves CAD rendering to bob without the flag fails the
spec, so these tests pin the refusal shut: the default (no flag, false,
anything but ``true``) refuses ``run``, ``verify`` and ``preview``; a mocked
Darwin or ARM64 refuses even with the flag; and every raised error names the
experimental status. The one open path — flag plus mocked Linux x86_64 with
the stub engine — renders the still and the animation.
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
runner = _load("bob_gate_runner", "packages/bob/runner.py")

PIPE = "bracket = box(60, 40, 5)\n"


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


def _request(tmp_path: Path, inputs: dict[str, Any], assets: list[Path] | None = None):
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    return runner.Request(
        capability="bob.render",
        inputs=inputs,
        piece_dir=tmp_path / "piece",
        out_dir=out,
        assets=assets or [],
        depth="quick",
    )


def test_run_without_the_flag_is_refused(tmp_path: Path, linux: None) -> None:
    with pytest.raises(RuntimeError, match="experimental"):
        runner.run(_request(tmp_path, {"script": "still.pipe", "name": "still"}))


def test_run_with_a_false_flag_is_refused(tmp_path: Path, linux: None) -> None:
    inputs = {"script": "still.pipe", "name": "still", "experimental": False}
    with pytest.raises(RuntimeError, match="experimental"):
        runner.run(_request(tmp_path, inputs))


def test_verify_and_preview_without_the_flag_are_refused(tmp_path: Path, linux: None) -> None:
    with pytest.raises(RuntimeError, match="experimental"):
        runner.verify(_request(tmp_path, {"script": "still.pipe", "name": "still"}))
    with pytest.raises(RuntimeError, match="experimental"):
        runner.preview(_request(tmp_path, {"script": "still.pipe", "name": "still"}))


def test_darwin_is_refused_even_with_the_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(runner.platform, "machine", lambda: "x86_64")
    inputs = {"script": "still.pipe", "name": "still", "experimental": True}
    with pytest.raises(RuntimeError, match="experimental"):
        runner.run(_request(tmp_path, inputs))


def test_aarch64_is_refused_even_with_the_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner.platform, "system", lambda: "Linux")
    monkeypatch.setattr(runner.platform, "machine", lambda: "aarch64")
    inputs = {"script": "still.pipe", "name": "still", "experimental": True}
    with pytest.raises(RuntimeError, match="experimental"):
        runner.run(_request(tmp_path, inputs))


def test_a_missing_binary_names_the_experimental_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, linux: None
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("BOB_EXE", raising=False)
    with pytest.raises(RuntimeError, match="experimental"):
        runner._resolve_binary()


def test_every_gate_error_names_the_experimental_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, linux: None
) -> None:
    errors: list[str] = []
    try:
        runner.run(_request(tmp_path, {"script": "still.pipe", "name": "still"}))
    except RuntimeError as exc:
        errors.append(str(exc))
    monkeypatch.setattr(runner.platform, "system", lambda: "Windows")
    try:
        runner.run(
            _request(tmp_path, {"script": "still.pipe", "name": "still", "experimental": True})
        )
    except RuntimeError as exc:
        errors.append(str(exc))
    assert errors and all("experimental" in error for error in errors)


def test_the_flag_on_linux_renders_still_and_animation(tmp_path: Path, engine: Path) -> None:
    inputs = {
        "script": "still.pipe",
        "name": "still",
        "experimental": True,
        "frames": 24,
        "format": "gif",
    }
    result = runner.run(_request(tmp_path, inputs))
    assert result["tool"] == {"name": "bob", "version": "0.1.0"}
    assert [asset["file"] for asset in result["assets"]] == ["still.png", "still.gif"]
    assert all(asset["kind"] == "cad" for asset in result["assets"])


def test_doctor_lists_the_experimental_check(tmp_path: Path, engine: Path) -> None:
    result = runner.doctor(_request(tmp_path, {}))
    checks = {check["name"]: check for check in result["checks"]}
    assert set(checks) >= {"experimental", "platform", "bob"}
    assert "experimental" in checks["experimental"]["detail"]
    assert "experimental" in checks["platform"]["detail"]
    assert "experimental" in checks["bob"]["detail"]
