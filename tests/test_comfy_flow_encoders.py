"""Every comfy flow loads the text encoder of its own family.

A FLUX 3 flow loads the Qwen3-VL 4B encoder with CLIPLoader type ``flux3``; a
FLUX 2 flow loads the FLUX 2 Qwen 3 4B encoder with type ``flux2``. Each
flow's clip must also be one of its capability's ``flow_models``, so the
licence gate and the pull fetch the file the flow really loads.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "comfy"
FLOWS = PACKAGE / "flows"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
MODEL_PATHS = {model["id"]: model["path"] for model in MANIFEST["models"]}
FLOW_MODELS = {
    name: model_ids
    for capability in MANIFEST["capabilities"].values()
    for name, model_ids in capability.get("flow_models", {}).items()
}

FLUX3_FLOWS = ("flux3-klein", "flux3-klein-edit")
FLUX3_CLIP = ("qwen3vl_4b_fp8_scaled.safetensors", "flux3")
FLUX2_CLIP = ("qwen_3_4b_fp8_mixed.safetensors", "flux2")


def _flow_names(prefix: str) -> list[str]:
    return sorted(path.stem for path in FLOWS.glob(f"{prefix}-*.json"))


def _clip_loaders(flow: str) -> list[dict[str, str]]:
    """The inputs of every CLIPLoader node in the flow's graph."""
    graph = json.loads((FLOWS / f"{flow}.json").read_text(encoding="utf-8"))["graph"]
    return [node["inputs"] for node in graph.values() if node.get("class_type") == "CLIPLoader"]


def _single_clip(flow: str) -> tuple[str, str]:
    loaders = _clip_loaders(flow)
    assert len(loaders) == 1, f"{flow} must load exactly one CLIPLoader"
    return loaders[0]["clip_name"], loaders[0]["type"]


def test_the_flux3_and_flux2_flows_are_all_found() -> None:
    assert set(FLUX3_FLOWS) <= set(_flow_names("flux3"))
    assert "flux2-klein-4b" in _flow_names("flux2")


@pytest.mark.parametrize("flow", FLUX3_FLOWS)
def test_a_flux3_flow_loads_the_qwen3vl_encoder_as_type_flux3(flow: str) -> None:
    assert _single_clip(flow) == FLUX3_CLIP


@pytest.mark.parametrize("flow", _flow_names("flux2"))
def test_a_flux2_flow_loads_the_flux2_encoder_as_type_flux2(flow: str) -> None:
    assert _single_clip(flow) == FLUX2_CLIP


@pytest.mark.parametrize("flow", _flow_names("flux2") + _flow_names("flux3"))
def test_a_flow_lists_the_encoder_it_loads_in_its_flow_models(flow: str) -> None:
    clip_name, _ = _single_clip(flow)
    assert flow in FLOW_MODELS, f"{flow} has no flow_models entry"
    listed = [Path(MODEL_PATHS[model_id]).name for model_id in FLOW_MODELS[flow]]
    assert clip_name in listed, f"{flow} loads {clip_name} but its flow_models lack it"
