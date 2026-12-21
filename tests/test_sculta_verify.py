"""Tests for the sculta runner's STEP verify logic and its derived views.

The engine never runs here: an executable copy of ``tests/sculta_stub.py``
stands on ``PATH`` as ``sculta`` and answers ``--version`` and
``lint --json`` with the bracket's own numbers (volume 11 834.07 mm³, bbox
60x40x5 mm, one solid), while the STEP under test is the stub's own AP214
text. The suite pins the volume and bbox tolerance maths the manifest
promises — a 0.07 mm³ drift passes at 0.1 %, 15 000 does not — and the
fail-shut paths: non-STEP bytes, non-AP214 schemas, zero solids and lint
errors all refuse to pass.
"""

from __future__ import annotations

import importlib.util
import os
import stat
import sys
import types
from pathlib import Path

import pytest
import sculta_stub

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "sculta"
#: The stub's AP214 box: six faces, the manifest's default tolerances.
STUB_FACES = 6
DEFAULT_VOLUME_REL_TOL = 0.001
DEFAULT_BBOX_ABS_TOL_MM = 0.01


def _load(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _stub_sdk() -> None:
    """The pull-time SDK surface the runner touches at import: nothing real."""
    sdk = types.ModuleType("facet_runner_sdk")

    class _Runner:
        def verb(self, _name: str):
            return lambda function: function

        def main(self) -> None:
            return None

    sdk.Runner = _Runner  # type: ignore[attr-defined]
    sdk.Request = object  # type: ignore[attr-defined]
    sys.modules["facet_runner_sdk"] = sdk


_stub_sdk()
runner = _load("sculta_runner", "packages/sculta/runner.py")
sculta_check = _load("sculta_check_under_test", "packages/sculta/sculta_check.py")

#: The pipe the stub lints clean, with the bracket's own numbers.
PIPE = "bracket = box(60, 40, 5) | cut(cyl(3.25, 5))\n"
#: The expectations the stub's report satisfies exactly.
PARAMS = {
    "script": "bracket.pipe",
    "name": "bracket",
    "expect-volume-mm3": 11834.07,
    "expect-bbox-mm": [{"x": 60.0, "y": 40.0, "z": 5.0}],
    "expect-solids": 1,
}


@pytest.fixture()
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The stub binary installed as ``sculta`` on a bare PATH."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    binary = bindir / "sculta"
    binary.write_bytes((ROOT / "tests" / "sculta_stub.py").read_bytes())
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.delenv("SCULTA_EXE", raising=False)
    return binary


@pytest.fixture()
def piece(tmp_path: Path, engine: Path) -> tuple[Path, Path]:
    """A piece dir holding the pipe and the stub's AP214 STEP beside it."""
    del engine
    pipe = tmp_path / "bracket.pipe"
    pipe.write_text(PIPE, encoding="utf-8")
    step = tmp_path / "bracket.step"
    step.write_text(sculta_stub.STEP, encoding="utf-8")
    return pipe, step


def _params(piece: tuple[Path, Path], **overrides) -> dict:
    params = {**PARAMS, "script": piece[0].name}
    params.update(overrides)
    return params


def test_the_stub_reports_the_pinned_release(engine: Path) -> None:
    assert engine.is_file()
    assert os.access(engine, os.X_OK)


def test_matching_expectations_pass_with_the_bracket_numbers(piece: tuple[Path, Path]) -> None:
    verdict = runner._verify_step(_params(piece), piece[1], piece[1].parent)
    assert verdict["passed"] is True
    assert verdict["metrics"]["solids"] == 1
    assert verdict["metrics"]["faces"] == STUB_FACES
    assert verdict["metrics"]["volume_mm3"] == pytest.approx(11834.07)
    assert verdict["metrics"]["bbox_mm"] == pytest.approx([60.0, 40.0, 5.0])


def test_a_007_drift_passes_at_a_tenth_of_a_percent(piece: tuple[Path, Path]) -> None:
    verdict = runner._verify_step(
        _params(piece, **{"expect-volume-mm3": 11834.0}), piece[1], piece[1].parent
    )
    assert verdict["passed"] is True
    assert verdict["metrics"]["volume_diff_rel"] == pytest.approx(round(0.07 / 11834.0, 6))
    assert verdict["thresholds"]["volume_rel_tol"] == DEFAULT_VOLUME_REL_TOL


def test_a_wrong_volume_fails_with_the_drift(piece: tuple[Path, Path]) -> None:
    verdict = runner._verify_step(
        _params(piece, **{"expect-volume-mm3": 15000.0}), piece[1], piece[1].parent
    )
    assert verdict["passed"] is False
    assert "volume" in verdict["metrics"]["error"]
    assert verdict["thresholds"]["volume_rel_tol"] == DEFAULT_VOLUME_REL_TOL


def test_a_wrong_bbox_side_fails_with_the_differences(piece: tuple[Path, Path]) -> None:
    bbox = [{"x": 61.0, "y": 40.0, "z": 5.0}]
    verdict = runner._verify_step(
        _params(piece, **{"expect-bbox-mm": bbox}), piece[1], piece[1].parent
    )
    assert verdict["passed"] is False
    assert verdict["metrics"]["bbox_diff_mm"][0] == pytest.approx(1.0)
    assert verdict["thresholds"]["bbox_abs_tol_mm"] == DEFAULT_BBOX_ABS_TOL_MM


def test_a_flat_bbox_is_refused(piece: tuple[Path, Path]) -> None:
    verdict = runner._verify_step(
        _params(piece, **{"expect-bbox-mm": [60.0, 40.0, 5.0]}), piece[1], piece[1].parent
    )
    assert verdict["passed"] is False
    assert "one {x, y, z} item" in verdict["metrics"]["error"]


def test_a_second_solid_is_refused(piece: tuple[Path, Path]) -> None:
    verdict = runner._verify_step(_params(piece, **{"expect-solids": 2}), piece[1], piece[1].parent)
    assert verdict["passed"] is False
    assert "expected 2 solid(s), found 1" in verdict["metrics"]["error"]


def test_lint_errors_fail_the_step(piece: tuple[Path, Path]) -> None:
    pipe, step = piece
    pipe.write_text(PIPE + "__LINT_ERROR__\n", encoding="utf-8")
    verdict = runner._verify_step(_params(piece), step, step.parent)
    assert verdict["passed"] is False
    assert "non-manifold" in verdict["metrics"]["error"]


def test_a_solid_free_step_is_refused_shut(piece: tuple[Path, Path]) -> None:
    _, step = piece
    step.write_text(
        "ISO-10303-21;\nHEADER;\nFILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\n"
        "ENDSEC;\nDATA;\n#1=CARTESIAN_POINT('',(0.,0.,0.));\nENDSEC;\nEND-ISO-10303-21;\n",
        encoding="utf-8",
    )
    verdict = runner._verify_step(_params(piece), step, step.parent)
    assert verdict["passed"] is False
    assert "no solids" in verdict["metrics"]["error"]


def test_non_step_bytes_fail(piece: tuple[Path, Path]) -> None:
    _, step = piece
    step.write_text("not a step file\n", encoding="utf-8")
    verdict = runner._verify_step(_params(piece), step, step.parent)
    assert verdict["passed"] is False


def test_a_non_ap214_schema_fails(piece: tuple[Path, Path]) -> None:
    _, step = piece
    step.write_text(
        "ISO-10303-21;\nHEADER;\nFILE_SCHEMA(('CONFIG_CONTROL_DESIGN'));\nENDSEC;\n"
        "DATA;\n#1=MANIFOLD_SOLID_BREP('x',#2);\nENDSEC;\nEND-ISO-10303-21;\n",
        encoding="utf-8",
    )
    verdict = runner._verify_step(_params(piece), step, step.parent)
    assert verdict["passed"] is False
    assert "AP214" in verdict["metrics"]["error"]


def test_missing_expectations_pass_on_ap214_alone(piece: tuple[Path, Path]) -> None:
    params = {"script": piece[0].name, "name": "bracket"}
    verdict = runner._verify_step(params, piece[1], piece[1].parent)
    assert verdict["passed"] is True


def _asset(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_the_glb_magic_passes_and_text_fails(tmp_path: Path) -> None:
    good = _asset(tmp_path, "a.glb", b"glTF" + b"\x00" * 60)
    bad = _asset(tmp_path, "b.glb", b"not a glb file")
    assert runner._verify_glb(good)["passed"] is True
    assert runner._verify_glb(bad)["passed"] is False


def test_the_stl_mesh_passes_and_an_empty_one_fails(tmp_path: Path) -> None:
    good = _asset(tmp_path, "a.stl", sculta_stub.STL.encode())
    bad = _asset(tmp_path, "b.stl", b"solid empty\nendsolid empty\n")
    assert runner._verify_stl(good)["metrics"]["triangles"] == 1
    assert runner._verify_stl(good)["passed"] is True
    assert runner._verify_stl(bad)["passed"] is False


def test_the_obj_vertices_pass_and_a_blank_one_fails(tmp_path: Path) -> None:
    good = _asset(tmp_path, "a.obj", sculta_stub.OBJ.encode())
    bad = _asset(tmp_path, "b.obj", b"# nothing here\n")
    assert runner._verify_obj(good)["metrics"] == {"vertices": 4, "faces": 2}
    assert runner._verify_obj(good)["passed"] is True
    assert runner._verify_obj(bad)["passed"] is False


def test_the_svg_xml_passes_and_a_broken_one_fails(tmp_path: Path) -> None:
    good = _asset(tmp_path, "a.svg", sculta_stub.SVG.encode())
    bad = _asset(tmp_path, "b.svg", b"<svg><unclosed>")
    assert runner._verify_svg(good)["passed"] is True
    assert runner._verify_svg(bad)["passed"] is False


def test_an_unknown_suffix_is_refused(tmp_path: Path) -> None:
    path = _asset(tmp_path, "a.3mf", b"3mf-bytes")
    verdict = runner._verify_asset({}, path, tmp_path)
    assert verdict["passed"] is False
    assert "unknown file type" in verdict["metrics"]["error"]


def test_a_missing_binary_names_the_fix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("SCULTA_EXE", raising=False)
    with pytest.raises(RuntimeError, match="facet pull sculta"):
        runner._resolve_binary()


def test_an_explicit_binary_beats_path(
    tmp_path: Path, engine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCULTA_EXE", str(engine))
    assert runner._resolve_binary() == engine
    monkeypatch.setenv("SCULTA_EXE", str(tmp_path / "nope"))
    with pytest.raises(RuntimeError, match="names no file"):
        runner._resolve_binary()


def test_sniff_step_reports_a_missing_file(tmp_path: Path) -> None:
    facts = sculta_check.sniff_step(tmp_path / "gone.step")
    assert facts["is_step"] is False
    assert facts["solids"] == 0
