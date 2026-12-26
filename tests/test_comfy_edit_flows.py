"""The edit's two flows, and the gate that reads an own flow's models.

``comfy.edit`` offers ``flux3-klein-edit`` (FLUX Kommunity licence, the
default) and ``flux2-klein-img2img`` (Apache-2.0 throughout). An own flow is
gated by the model files it loads, so a copy of the free flow needs no
acceptance. Nothing here accepts a licence for anyone: the gate only reads.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import sys
import tomllib
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from facet_registry import ROOT, facet_capability
from facetmedia import registry_types as core
from facetmedia.registry import load_registry
from facetmedia.registry_types import Capability, admits_facet

PACKAGE = ROOT / "packages" / "comfy"
FLOWS = PACKAGE / "flows"
EDIT = "comfy.edit"
FREE_EDIT = "flux2-klein-img2img"
FLUX3_EDIT = "flux3-klein-edit"
KOMMUNITY_MODELS = {"flux3-klein-unet", "flux3-klein-vae"}
CORE_HAS_OWN_FLOW = "own_flow_input" in {field.name for field in dataclasses.fields(Capability)}
REQUIRES_FACET = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))[
    "requires_facet"
]
#: The core loads only a package it admits: an older installed core skips the gate tests.
CORE_ADMITS_COMFY = admits_facet(REQUIRES_FACET)
NEEDS_CORE = pytest.mark.skipif(
    not (CORE_HAS_OWN_FLOW and CORE_ADMITS_COMFY),
    reason="needs facet core 0.1.0b7: the installed core does not admit comfy 0.4.0",
)


def _stub_runner_sdk() -> ModuleType:
    """The runner's SDK, with a ``main`` that does nothing at import."""
    sdk = ModuleType("facet_runner_sdk")

    class Request:
        """Annotation only: the runner never builds one at import."""

    class Runner:
        def verb(self, _name: str) -> Any:
            return lambda function: function

        def main(self) -> None:
            return None

    sdk.Request = Request  # type: ignore[attr-defined]
    sdk.Runner = Runner  # type: ignore[attr-defined]
    return sdk


def _load_runner(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Import the comfy runner by file path, with the stub SDK in place."""
    spec_lib = importlib.util.spec_from_file_location(
        "comfyclient", ROOT / "lib" / "comfyclient.py"
    )
    assert spec_lib is not None and spec_lib.loader is not None
    comfyclient = importlib.util.module_from_spec(spec_lib)
    spec_lib.loader.exec_module(comfyclient)
    facet_lib = ModuleType("facet_lib")
    facet_lib.comfyclient = comfyclient  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "facet_runner_sdk", _stub_runner_sdk())
    monkeypatch.setitem(sys.modules, "facet_lib", facet_lib)
    monkeypatch.setitem(sys.modules, "facet_lib.comfyclient", comfyclient)
    spec = importlib.util.spec_from_file_location("comfy_runner_edit", PACKAGE / "runner.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_edit_defaults_to_the_free_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = _load_runner(monkeypatch)
    assert runner._flow_name(EDIT, {}) == FREE_EDIT


def test_the_edit_workflow_picks_the_named_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = _load_runner(monkeypatch)
    assert runner._flow_name(EDIT, {"workflow": FREE_EDIT}) == FREE_EDIT
    assert runner._flow_name(EDIT, {"workflow": FLUX3_EDIT}) == FLUX3_EDIT


def test_a_still_workflow_is_not_an_edit_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = _load_runner(monkeypatch)
    with pytest.raises(ValueError, match="unknown workflow: z-image-turbo"):
        runner._flow_name(EDIT, {"workflow": "z-image-turbo"})


def test_the_still_and_clip_flow_names_keep_their_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = _load_runner(monkeypatch)
    assert runner._flow_name("comfy.still", {}) == "flux2-klein-4b"
    assert runner._flow_name("comfy.clip", {}) == "wan22-i2v"


def test_a_piece_naming_the_edit_default_with_an_own_flow_is_not_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Facet fills the edit default into every piece, so it never counts as given."""
    runner = _load_runner(monkeypatch)
    assert runner._workflow_given(EDIT, {"workflow": FREE_EDIT}) is False
    assert runner._workflow_given(EDIT, {"workflow": FLUX3_EDIT}) is True
    assert runner._workflow_given(EDIT, {}) is False


def test_a_still_naming_the_default_flow_with_an_own_flow_is_not_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Facet fills the still default into every piece, so it never counts as given."""
    runner = _load_runner(monkeypatch)
    assert runner._workflow_given("comfy.still", {"workflow": "flux2-klein-4b"}) is False
    assert runner._workflow_given("comfy.still", {"workflow": "flux3-klein"}) is True
    assert runner._workflow_given("comfy.still", {}) is False


def test_an_edit_flow_and_a_named_workflow_together_are_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = _load_runner(monkeypatch)
    request = SimpleNamespace(capability=EDIT)
    with pytest.raises(ValueError, match="either flow or workflow"):
        runner._load_flow(request, {"flow": "own.json", "workflow": FLUX3_EDIT})


def test_an_edit_record_names_the_flow_it_used(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = _load_runner(monkeypatch)
    request = SimpleNamespace(capability=EDIT)
    for name in (FLUX3_EDIT, FREE_EDIT):
        _flow, draft, meta = runner._load_flow(request, {"workflow": name})
        assert meta == {"workflow": name}
        assert draft is False
    _flow, _draft, meta = runner._load_flow(request, {})
    assert meta == {"workflow": FREE_EDIT}


@pytest.fixture
def scratch_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A scratch FACET_HOME with a long path; ``~/.facet`` is never touched."""
    home = tmp_path / "facet-home-scratch" / ("x" * 40) / "facet"
    home.mkdir(parents=True)
    monkeypatch.setenv("FACET_HOME", str(home))
    return home


def _comfy_edit() -> tuple[Any, Capability]:
    package = load_registry(ROOT).packages["comfy"]
    return package, facet_capability(EDIT)


def _gated_ids(models: list[Any]) -> set[str]:
    return {model.id for model in models if model.requires_acceptance}


@NEEDS_CORE
def test_the_free_edit_flow_needs_no_acceptance(scratch_home: Path) -> None:
    package, capability = _comfy_edit()
    models = core.flow_models_for(package, capability, FREE_EDIT)
    assert models
    assert _gated_ids(models) == set()


@NEEDS_CORE
def test_the_flux3_edit_flow_needs_the_kommunity_acceptance(scratch_home: Path) -> None:
    package, capability = _comfy_edit()
    models = core.flow_models_for(package, capability, FLUX3_EDIT)
    assert _gated_ids(models) == KOMMUNITY_MODELS


@NEEDS_CORE
def test_an_own_copy_of_the_free_flow_needs_no_acceptance(
    scratch_home: Path, tmp_path: Path
) -> None:
    package, capability = _comfy_edit()
    copy = tmp_path / "own-free-edit.json"
    copy.write_text((FLOWS / f"{FREE_EDIT}.json").read_text(encoding="utf-8"), encoding="utf-8")
    assert _gated_ids(core.own_flow_models(package, capability, str(copy))) == set()


@NEEDS_CORE
def test_an_own_copy_of_the_flux3_flow_still_needs_the_kommunity_acceptance(
    scratch_home: Path, tmp_path: Path
) -> None:
    package, capability = _comfy_edit()
    copy = tmp_path / "own-flux3-edit.json"
    copy.write_text((FLOWS / f"{FLUX3_EDIT}.json").read_text(encoding="utf-8"), encoding="utf-8")
    # The VAE file is shared with the free flux2-klein-vae, which the core
    # prefers as the file's declaration; the FLUX Kommunity UNet still gates.
    gated = _gated_ids(core.own_flow_models(package, capability, str(copy)))
    assert "flux3-klein-unet" in gated
    assert gated <= KOMMUNITY_MODELS


def test_the_flow_files_are_json_graphs() -> None:
    for name in (FREE_EDIT, FLUX3_EDIT):
        flow: dict[str, Any] = json.loads((FLOWS / f"{name}.json").read_text(encoding="utf-8"))
        assert isinstance(flow["graph"], dict), name
