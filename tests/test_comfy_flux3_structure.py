"""The FLUX 3 flows are wired like BFL's official ComfyUI workflows.

Both flows sample with ModelSamplingFlux and a KSampler on the simple
scheduler, and the edit gathers its references in one ReferenceMultiLatent at
1 MP. The real generation runs on the lab's GPU after the merge; these checks
read the graphs and the runner's wiring only.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from facet_registry import ROOT
from test_comfy_edit_flows import _load_runner

PACKAGE = ROOT / "packages" / "comfy"
FLOWS = PACKAGE / "flows"
FLUX3 = "flux3-klein"
FLUX3_EDIT = "flux3-klein-edit"
SHIFT = 2.77259
#: A ComfyUI link is a two-item list: the source node's name and its output index.
LINK_LENGTH = 2
REMOVED_CLASSES = {
    "CFGGuider",
    "Flux2Scheduler",
    "RandomNoise",
    "KSamplerSelect",
    "SamplerCustomAdvanced",
    "ConditioningZeroOut",
}
REFERENCE_KEYS = ["image", *(f"image{n}" for n in range(2, 11))]


def _flow(name: str) -> dict[str, Any]:
    return json.loads((FLOWS / f"{name}.json").read_text(encoding="utf-8"))


def _nodes_of(graph: dict[str, Any], class_type: str) -> list[dict[str, Any]]:
    return [body for body in graph.values() if body.get("class_type") == class_type]


def _dangling_links(graph: dict[str, Any]) -> list[tuple[str, str]]:
    """Every link ``[node, index]`` whose target node the graph no longer has."""
    found: list[tuple[str, str]] = []
    for name, body in graph.items():
        for key, value in body.get("inputs", {}).items():
            is_link = isinstance(value, list) and len(value) == LINK_LENGTH
            if is_link and value[0] not in graph:
                found.append((name, key))
    return found


@pytest.mark.parametrize("name", [FLUX3, FLUX3_EDIT])
def test_both_flux3_flows_sample_with_the_flux_model_sampling(name: str) -> None:
    graph = _flow(name)["graph"]
    (model_sampling,) = _nodes_of(graph, "ModelSamplingFlux")
    assert model_sampling["inputs"]["max_shift"] == SHIFT
    assert model_sampling["inputs"]["base_shift"] == SHIFT
    assert model_sampling["inputs"]["width"] == "$width"
    assert model_sampling["inputs"]["height"] == "$height"
    (sampler,) = _nodes_of(graph, "KSampler")
    assert sampler["inputs"]["scheduler"] == "simple"
    assert sampler["inputs"]["denoise"] == 1.0
    assert sampler["inputs"]["model"] == ["model_sampling", 0]
    assert sampler["inputs"]["seed"] == "$seed"
    assert sampler["inputs"]["steps"] == "$steps"
    assert sampler["inputs"]["cfg"] == "$cfg"
    assert sampler["inputs"]["sampler_name"] == "$sampler"


@pytest.mark.parametrize("name", [FLUX3, FLUX3_EDIT])
def test_both_flux3_flows_drop_the_flux2_sampling_path(name: str) -> None:
    graph = _flow(name)["graph"]
    classes = {body["class_type"] for body in graph.values()}
    assert not classes & REMOVED_CLASSES
    assert _nodes_of(graph, "KSampler")


def test_the_flux3_negative_is_an_empty_text_encode() -> None:
    graph = _flow(FLUX3)["graph"]
    assert graph["negative"]["class_type"] == "CLIPTextEncode"
    assert graph["negative"]["inputs"]["text"] == ""
    assert graph["sampler"]["inputs"]["negative"] == ["negative", 0]


def test_the_edit_flow_has_one_reference_multi_latent_at_one_megapixel() -> None:
    graph = _flow(FLUX3_EDIT)["graph"]
    refs = _nodes_of(graph, "ReferenceMultiLatent")
    assert len(refs) == 1
    assert refs[0]["inputs"]["resolution"] == "resize"
    assert refs[0]["inputs"]["resolution.megapixels"] == 1.0
    assert _nodes_of(graph, "ReferenceLatent") == []
    assert _nodes_of(graph, "VAEEncode") == []


def test_the_edit_flow_feeds_every_reference_into_the_multi_latent() -> None:
    graph = _flow(FLUX3_EDIT)["graph"]
    refs = graph["refs"]["inputs"]
    assert refs["positive"] == ["combined", 0]
    assert refs["negative"] == ["negative", 0]
    assert refs["vae"] == ["vae", 0]
    assert graph["sampler"]["inputs"]["positive"] == ["refs", 0]
    assert graph["sampler"]["inputs"]["negative"] == ["refs", 1]
    assert graph["latent"]["class_type"] == "EmptyFlux2LatentImage"
    assert graph["latent"]["inputs"]["width"] == "$width"
    assert graph["latent"]["inputs"]["height"] == "$height"
    for index, key in enumerate(REFERENCE_KEYS, start=1):
        load = "source" if index == 1 else f"ref{index}"
        assert graph[load]["inputs"]["image"] == f"${key}"
        assert refs[f"images.image{index}"] == [load, 0]
    assert _dangling_links(graph) == []


def test_the_flux3_flows_have_no_dangling_links() -> None:
    assert _dangling_links(_flow(FLUX3)["graph"]) == []
    assert _dangling_links(_flow(FLUX3_EDIT)["graph"]) == []


REFERENCE_LOADS = {"source", *(f"ref{n}" for n in range(2, 11))}


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The comfy runner, whose upload answers with the server's name for each file."""
    module = _load_runner(monkeypatch)

    def upload(path: Path) -> str:
        return f"up-{path.name}"

    monkeypatch.setattr(module.comfyclient, "upload", upload)
    return module


def _gathered(graph: dict[str, Any]) -> set[str]:
    """The image inputs the ReferenceMultiLatent gathers, keyed as ComfyUI keys them."""
    return {key for key in graph["refs"]["inputs"] if key.startswith("images.")}


def _wired(runner: ModuleType, tmp_path: Path, extra: int) -> tuple[dict[str, Any], dict[str, str]]:
    """The edit's graph after the runner trims its unfilled slots, and the uploads."""
    flow = _flow(FLUX3_EDIT)
    req = SimpleNamespace(piece_dir=tmp_path)
    inputs = {"images": [f"ref{n}.png" for n in range(2, 2 + extra)]}
    source = tmp_path / "source.png"
    uploaded = runner._upload_references(req, flow, inputs, source)
    return runner._slot_graph(flow["graph"], set(uploaded)), uploaded


def test_a_one_image_piece_keeps_only_image1(runner: ModuleType, tmp_path: Path) -> None:
    graph, uploaded = _wired(runner, tmp_path, extra=0)
    assert set(uploaded) == {"image"}
    assert _gathered(graph) == {"images.image1"}
    assert {name for name in graph if name in REFERENCE_LOADS} == {"source"}
    assert _dangling_links(graph) == []


def test_a_three_image_piece_keeps_image1_to_image3(runner: ModuleType, tmp_path: Path) -> None:
    graph, uploaded = _wired(runner, tmp_path, extra=2)
    assert set(uploaded) == {"image", "image2", "image3"}
    assert _gathered(graph) == {"images.image1", "images.image2", "images.image3"}
    assert {name for name in graph if name in REFERENCE_LOADS} == {"source", "ref2", "ref3"}
    assert graph["ref2"]["inputs"]["image"] == "$image2"
    assert _dangling_links(graph) == []


def test_a_three_image_piece_fills_the_graph_without_a_missing_placeholder(
    runner: ModuleType, tmp_path: Path
) -> None:
    graph, uploaded = _wired(runner, tmp_path, extra=2)
    values = {**_flow(FLUX3_EDIT)["params"], **uploaded, "prompt": "p", "name": "edit"}
    filled = runner.comfyclient.fill(graph, values)
    assert filled["ref3"]["inputs"]["image"] == "up-ref3.png"
    assert "$" not in json.dumps(filled)


def test_a_graph_without_a_reference_multi_latent_is_not_trimmed(runner: ModuleType) -> None:
    chain = _flow("flux2-klein-img2img")["graph"]
    assert runner._slot_graph(chain, set()) is chain
