"""The sculta cycle with a fixture pipe and no binary download.

An executable copy of ``tests/sculta_stub.py`` stands in for the pinned
engine, so ``run`` feeds the fixture pipe through lint, export, measurement
and assets; ``verify`` passes every shipped file; ``preview`` writes the
preview JSON with the quad 4-view and the blueprint beside the STEP. The
fail-shut paths travel the same verbs: a lint error or a missing STEP fails
``run``, a missing binary fails before the engine is touched, and preview
refuses anything but the STEP. A test that passed with the formats removed
would fail here, because every asset and view is asserted present.
"""

from __future__ import annotations

import importlib.util
import json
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
runner = _load("sculta_cycle_runner", "packages/sculta/runner.py")

PIPE = "bracket = box(60, 40, 5) | cut(cyl(3.25, 5))\n"
INPUTS = {
    "script": "bracket.pipe",
    "name": "bracket",
    "expect-volume-mm3": 11834.07,
    "expect-bbox-mm": [{"x": 60.0, "y": 40.0, "z": 5.0}],
    "expect-solids": 1,
}
#: Every format one run ships, in asset order.
FORMATS = ("step", "glb", "stl", "obj", "svg")


@pytest.fixture()
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    binary = bindir / "sculta"
    binary.write_bytes((ROOT / "tests" / "sculta_stub.py").read_bytes())
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.delenv("SCULTA_EXE", raising=False)
    return binary


def _request(tmp_path: Path, **fields: Any):
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    base = {
        "capability": "sculta.model",
        "inputs": dict(INPUTS),
        "out_dir": out,
        "piece_dir": tmp_path,
        "assets": [],
        "depth": "quick",
    }
    base.update(fields)
    return types.SimpleNamespace(**base)


@pytest.fixture()
def ran(tmp_path: Path, engine: Path) -> dict[str, Any]:
    del engine
    (tmp_path / "bracket.pipe").write_text(PIPE, encoding="utf-8")
    return runner.run(_request(tmp_path))


def test_run_ships_all_five_formats(ran: dict[str, Any], tmp_path: Path) -> None:
    assert ran["tool"] == {"name": "sculta", "version": "0.4.7"}
    assert [asset["file"] for asset in ran["assets"]] == [f"bracket.{ext}" for ext in FORMATS]
    assert [asset["mime"] for asset in ran["assets"]] == [
        "model/step",
        "model/gltf-binary",
        "model/stl",
        "model/obj",
        "image/svg+xml",
    ]
    assert all(asset["kind"] == "cad" for asset in ran["assets"])
    assert all((tmp_path / "out" / asset["file"]).is_file() for asset in ran["assets"])
    assert all(asset["seed"] is None for asset in ran["assets"])
    assert all(asset["inputs"] == [str(tmp_path / "bracket.pipe")] for asset in ran["assets"])
    assert ran["assets"][0]["properties"]["volume_mm3"] == pytest.approx(11834.07)


def test_verify_passes_every_shipped_file(ran: dict[str, Any], tmp_path: Path) -> None:
    del ran
    out = tmp_path / "out"
    assets = [out / f"bracket.{ext}" for ext in FORMATS]
    result = runner.verify(_request(tmp_path, assets=assets))
    assert [verdict["file"] for verdict in result["assets"]] == [path.name for path in assets]
    assert all(verdict["passed"] for verdict in result["assets"])


def test_preview_writes_the_quad_and_the_blueprint(ran: dict[str, Any], tmp_path: Path) -> None:
    del ran
    out = tmp_path / "out"
    result = runner.preview(_request(tmp_path, assets=[out / "bracket.step"]))
    assert len(result["assets"]) == 1
    entry = result["assets"][0]
    assert entry["file"] == "bracket.step"
    assert entry["preview"] == "bracket.step.preview.json"
    assert entry["images"] == ["bracket.quad.png", "bracket.blueprint.svg"]
    assert (out / "bracket.quad.png").is_file()
    assert (out / "bracket.blueprint.svg").is_file()
    data = json.loads((out / "bracket.step.preview.json").read_text(encoding="utf-8"))
    assert data["preview"] == 1
    assert data["kind"] == "cad"
    assert data["solid"]["solids"] == 1
    assert data["solid"]["volume_mm3"] == pytest.approx(11834.07)
    assert data["solid"]["bbox_mm"] == pytest.approx([60.0, 40.0, 5.0])


def test_preview_refuses_anything_but_the_step(tmp_path: Path, engine: Path) -> None:
    del engine
    (tmp_path / "bracket.pipe").write_text(PIPE, encoding="utf-8")
    with pytest.raises(ValueError, match="not this"):
        runner.preview(_request(tmp_path, assets=[tmp_path / "out" / "bracket.stl"]))


def test_lint_errors_fail_the_run(tmp_path: Path, engine: Path) -> None:
    del engine
    (tmp_path / "bracket.pipe").write_text(PIPE + "__LINT_ERROR__\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="non-manifold"):
        runner.run(_request(tmp_path))


def test_lint_errors_fail_before_any_export(tmp_path: Path, engine: Path) -> None:
    del engine
    (tmp_path / "bracket.pipe").write_text(PIPE + "__LINT_ERROR__\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="non-manifold"):
        runner.run(_request(tmp_path))
    assert list((tmp_path / "out").glob("bracket.*")) == []


def test_a_missing_step_fails_the_run(tmp_path: Path, engine: Path) -> None:
    del engine
    (tmp_path / "bracket.pipe").write_text(PIPE + "__SKIP_STEP__\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="no STEP"):
        runner.run(_request(tmp_path))


def test_an_optional_format_is_reported_not_fatal(tmp_path: Path, engine: Path) -> None:
    del engine
    (tmp_path / "bracket.pipe").write_text(PIPE + "__SKIP_SVG__\n", encoding="utf-8")
    result = runner.run(_request(tmp_path))
    assert [asset["file"] for asset in result["assets"]] == [
        "bracket.step",
        "bracket.glb",
        "bracket.stl",
        "bracket.obj",
    ]


def test_an_optional_format_engine_error_drops_only_that_asset(
    tmp_path: Path, engine: Path
) -> None:
    del engine
    (tmp_path / "bracket.pipe").write_text(PIPE + "__FAIL_SVG__\n", encoding="utf-8")
    result = runner.run(_request(tmp_path))
    assert [asset["file"] for asset in result["assets"]] == [
        "bracket.step",
        "bracket.glb",
        "bracket.stl",
        "bracket.obj",
    ]


def test_a_missing_binary_fails_before_any_asset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("SCULTA_EXE", raising=False)
    (tmp_path / "bracket.pipe").write_text(PIPE, encoding="utf-8")
    with pytest.raises(RuntimeError, match="facet pull sculta"):
        runner.run(_request(tmp_path))


def test_an_unknown_capability_is_refused(tmp_path: Path, engine: Path) -> None:
    del engine
    (tmp_path / "bracket.pipe").write_text(PIPE, encoding="utf-8")
    with pytest.raises(ValueError, match="unknown capability"):
        runner.run(_request(tmp_path, capability="sculta.drawing"))


def test_doctor_quick_probes_the_pinned_release(tmp_path: Path, engine: Path) -> None:
    del engine
    result = runner.doctor(_request(tmp_path, depth="quick"))
    assert result["checks"] == [
        {"name": "sculta", "ok": True, "detail": "sculta 0.4.7 answers --version", "fix": ""}
    ]


def test_doctor_full_lints_a_box(tmp_path: Path, engine: Path) -> None:
    del engine
    result = runner.doctor(_request(tmp_path, depth="full"))
    assert [check["name"] for check in result["checks"]] == ["sculta", "lint"]
    assert all(check["ok"] for check in result["checks"])


def test_doctor_without_a_binary_names_the_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("SCULTA_EXE", raising=False)
    result = runner.doctor(_request(tmp_path, depth="full"))
    assert result["checks"][0]["ok"] is False
    assert result["checks"][0]["fix"] == "facet pull sculta"
