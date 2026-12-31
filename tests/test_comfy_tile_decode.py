"""Tiled VAE decode for large images and clips on an AMD card under WSL2.

Above 1280x1280 pixels (width*height > 1638400) with the marker
``HSA_ENABLE_DXG_DETECTION=1`` set, the package's image flows decode in
tiles (VAEDecodeTiled, 1024/128/64/8); a built clip below 552960 pixels
generates at the safe size first, so on AMD every built-in clip decodes
in tiles (256/64/64-or-128/8), and is refused above 1280x704 or 121
frames. At or below the limits, on NVIDIA, off WSL2, and for a person's
own flow, no tiling rewrite applies. Nothing here
needs a GPU or a server.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import PIL.Image
import pytest
from facet_registry import ROOT

PACKAGE = ROOT / "packages" / "comfy"
FLOWS = PACKAGE / "flows"
CLIP_FIXTURE = ROOT / "tests" / "fixtures" / "clip.mp4"
MARKER = "HSA_ENABLE_DXG_DETECTION"
TILE_VALUES = {
    "tile_size": 1024,
    "overlap": 128,
    "temporal_size": 64,
    "temporal_overlap": 8,
}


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
    spec = importlib.util.spec_from_file_location("comfy_runner_tile", PACKAGE / "runner.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_tile_decode() -> ModuleType:
    """Import the tile helper by file path."""
    spec = importlib.util.spec_from_file_location("tile_decode", PACKAGE / "tile_decode.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_tiling_applies_only_above_the_limit_on_amd() -> None:
    tile_decode = _load_tile_decode()
    assert tile_decode.applies(1024, 576, True) is False
    assert tile_decode.applies(1280, 1280, True) is False
    assert tile_decode.applies(1281, 1280, True) is True
    assert tile_decode.applies(2048, 2048, True) is True
    assert tile_decode.applies(2048, 2048, False) is False


def test_the_marker_decides_amd_under_wsl2(monkeypatch: pytest.MonkeyPatch) -> None:
    tile_decode = _load_tile_decode()
    monkeypatch.setenv(MARKER, "1")
    assert tile_decode.amd_wsl2() is True
    monkeypatch.delenv(MARKER, raising=False)
    assert tile_decode.amd_wsl2() is False
    monkeypatch.setenv(MARKER, "0")
    assert tile_decode.amd_wsl2() is False


@pytest.mark.parametrize("flow_name", ["z-image-turbo", "flux2-klein-img2img"])
def test_tiled_graph_rewrites_only_the_decode(flow_name: str) -> None:
    tile_decode = _load_tile_decode()
    flow = json.loads((FLOWS / f"{flow_name}.json").read_text(encoding="utf-8"))
    before = json.loads(json.dumps(flow["graph"]))
    rewritten = tile_decode.tiled_graph(flow["graph"])
    tiled = [
        body
        for body in rewritten.values()
        if isinstance(body, dict) and body.get("class_type") == "VAEDecodeTiled"
    ]
    assert len(tiled) == 1
    assert not any(
        isinstance(body, dict) and body.get("class_type") == "VAEDecode"
        for body in rewritten.values()
    )
    node = tiled[0]
    assert isinstance(node, dict)
    inputs = node["inputs"]
    assert inputs["samples"] == before["decode"]["inputs"]["samples"]
    assert inputs["vae"] == before["decode"]["inputs"]["vae"]
    assert {key: inputs[key] for key in TILE_VALUES} == TILE_VALUES
    assert flow["graph"] == before


def test_the_record_marks_tiled_and_plain() -> None:
    tile_decode = _load_tile_decode()
    assert tile_decode.record(False) == {"decoded_in_tiles": False}
    assert tile_decode.record(True) == {
        "decoded_in_tiles": True,
        "tile_decode": dict(TILE_VALUES),
    }


def _stub_server(monkeypatch: pytest.MonkeyPatch, captured: list[dict[str, Any]]) -> None:
    """A ComfyUI that records the submitted graph and serves one PNG."""
    client = sys.modules["facet_lib.comfyclient"]
    monkeypatch.setattr(client, "checkout", lambda manifest, pull_fix: Path("/tmp/checkout"))
    monkeypatch.setattr(client, "link_models", lambda req, checkout, dirs: None)
    monkeypatch.setattr(client, "upload", lambda path: "uploaded.png")

    def submit(graph: dict[str, Any]) -> str:
        captured.append(graph)
        return "prompt-1"

    monkeypatch.setattr(client, "submit", submit)
    monkeypatch.setattr(client, "history", lambda prompt_id, timeout_s=0.0: {})
    monkeypatch.setattr(
        client,
        "images",
        lambda history: [{"filename": "out.mp4", "subfolder": "", "type": "output"}],
    )
    monkeypatch.setattr(client, "get_bytes", lambda path, timeout=60.0: CLIP_FIXTURE.read_bytes())


def _still_request(tmp_path: Path, width: int, height: int) -> SimpleNamespace:
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    return SimpleNamespace(
        capability="comfy.still",
        inputs={
            "image": [
                {
                    "name": "t1",
                    "prompt": "a handmade cup",
                    "seed": 7,
                    "width": width,
                    "height": height,
                }
            ]
        },
        piece_dir=tmp_path,
        out_dir=out_dir,
    )


def _png_image(path: Path, width: int, height: int) -> None:
    PIL.Image.new("RGB", (width, height), (200, 100, 50)).save(path)


def _decode_nodes(graph: dict[str, Any], class_type: str) -> list[dict[str, Any]]:
    return [
        body
        for body in graph.values()
        if isinstance(body, dict) and body.get("class_type") == class_type
    ]


def _pristine_still_flow() -> dict[str, Any]:
    return json.loads((FLOWS / "flux2-klein-4b.json").read_text(encoding="utf-8"))


def test_a_small_still_decodes_whole_on_amd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _load_runner(monkeypatch)
    monkeypatch.setenv(MARKER, "1")
    captured: list[dict[str, Any]] = []
    _stub_server(monkeypatch, captured)
    result = runner.run(_still_request(tmp_path, 1024, 576))
    assert _decode_nodes(captured[0], "VAEDecode")
    assert not _decode_nodes(captured[0], "VAEDecodeTiled")
    assert result["assets"][0]["properties"]["decoded_in_tiles"] is False
    assert "tile_decode" not in result["assets"][0]["properties"]
    assert capsys.readouterr().err == ""


def test_a_limit_still_decodes_whole_on_amd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _load_runner(monkeypatch)
    monkeypatch.setenv(MARKER, "1")
    captured: list[dict[str, Any]] = []
    _stub_server(monkeypatch, captured)
    result = runner.run(_still_request(tmp_path, 1280, 1280))
    assert _decode_nodes(captured[0], "VAEDecode")
    assert not _decode_nodes(captured[0], "VAEDecodeTiled")
    assert result["assets"][0]["properties"]["decoded_in_tiles"] is False
    assert capsys.readouterr().err == ""


def test_just_over_the_limit_still_tiles_on_amd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _load_runner(monkeypatch)
    monkeypatch.setenv(MARKER, "1")
    captured: list[dict[str, Any]] = []
    _stub_server(monkeypatch, captured)
    result = runner.run(_still_request(tmp_path, 1281, 1280))
    tiled = _decode_nodes(captured[0], "VAEDecodeTiled")
    assert len(tiled) == 1
    assert not _decode_nodes(captured[0], "VAEDecode")
    assert {key: tiled[0]["inputs"][key] for key in TILE_VALUES} == TILE_VALUES
    assert tiled[0]["inputs"]["samples"] == ["sampler", 0]
    assert tiled[0]["inputs"]["vae"] == ["vae", 0]
    asset = result["assets"][0]
    assert asset["properties"]["decoded_in_tiles"] is True
    assert asset["properties"]["tile_decode"] == dict(TILE_VALUES)
    assert capsys.readouterr().err == "decoding in tiles (AMD under WSL2, 1281x1280)\n"


def test_a_large_still_tiles_on_amd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _load_runner(monkeypatch)
    monkeypatch.setenv(MARKER, "1")
    captured: list[dict[str, Any]] = []
    _stub_server(monkeypatch, captured)
    result = runner.run(_still_request(tmp_path, 2048, 2048))
    tiled = _decode_nodes(captured[0], "VAEDecodeTiled")
    assert len(tiled) == 1
    assert {key: tiled[0]["inputs"][key] for key in TILE_VALUES} == TILE_VALUES
    assert result["assets"][0]["properties"]["decoded_in_tiles"] is True
    assert capsys.readouterr().err == "decoding in tiles (AMD under WSL2, 2048x2048)\n"


def test_a_large_still_decodes_whole_on_nvidia(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _load_runner(monkeypatch)
    monkeypatch.delenv(MARKER, raising=False)
    captured: list[dict[str, Any]] = []
    _stub_server(monkeypatch, captured)
    result = runner.run(_still_request(tmp_path, 2048, 2048))
    expected = runner.comfyclient.fill(
        _pristine_still_flow()["graph"], result["assets"][0]["params"]
    )
    assert captured[0] == expected
    assert result["assets"][0]["properties"]["decoded_in_tiles"] is False
    assert capsys.readouterr().err == ""


def test_an_own_flow_is_never_rewritten(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _load_runner(monkeypatch)
    monkeypatch.setenv(MARKER, "1")
    (tmp_path / "own.json").write_text(
        (FLOWS / "z-image-turbo.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    req = SimpleNamespace(
        capability="comfy.still",
        inputs={
            "flow": "own.json",
            "image": [
                {"name": "t1", "prompt": "a handmade cup", "seed": 7, "width": 2048, "height": 2048}
            ],
        },
        piece_dir=tmp_path,
        out_dir=out_dir,
    )
    captured: list[dict[str, Any]] = []
    _stub_server(monkeypatch, captured)
    result = runner.run(req)
    assert _decode_nodes(captured[0], "VAEDecode")
    assert not _decode_nodes(captured[0], "VAEDecodeTiled")
    assert result["assets"][0]["properties"]["decoded_in_tiles"] is False
    assert capsys.readouterr().err == ""


def test_an_edit_tiles_above_the_limit_on_amd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _load_runner(monkeypatch)
    monkeypatch.setenv(MARKER, "1")
    _png_image(tmp_path / "src.png", 512, 512)
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    req = SimpleNamespace(
        capability="comfy.edit",
        inputs={
            "source": "src.png",
            "image": [
                {"name": "e1", "prompt": "a handmade cup", "seed": 7, "width": 1408, "height": 1408}
            ],
        },
        piece_dir=tmp_path,
        out_dir=out_dir,
    )
    captured: list[dict[str, Any]] = []
    _stub_server(monkeypatch, captured)
    result = runner.run(req)
    tiled = _decode_nodes(captured[0], "VAEDecodeTiled")
    assert len(tiled) == 1
    assert {key: tiled[0]["inputs"][key] for key in TILE_VALUES} == TILE_VALUES
    assert result["assets"][0]["properties"]["decoded_in_tiles"] is True
    assert result["assets"][0]["properties"]["tile_decode"] == dict(TILE_VALUES)
    assert "decoded_in_tiles" not in runner.comfyclient.flow(
        PACKAGE / "flows", "flux2-klein-img2img"
    )
    assert capsys.readouterr().err == "decoding in tiles (AMD under WSL2, 1408x1408)\n"


CLIP_VALUES = {"tile_size": 256, "overlap": 64, "temporal_overlap": 8}


def _pristine_clip_flow() -> dict[str, Any]:
    return json.loads((FLOWS / "wan22-i2v.json").read_text(encoding="utf-8"))


def _clip_request(
    tmp_path: Path, width: int, height: int, length: int | None = None, flow: str | None = None
) -> SimpleNamespace:
    _png_image(tmp_path / "frame.png", 1280, 704)
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    entry: dict[str, Any] = {
        "name": "c1",
        "prompt": "fog drifting",
        "seed": 1,
        "image": "frame.png",
        "width": width,
        "height": height,
    }
    if length is not None:
        entry["length"] = length
    inputs: dict[str, Any] = {"image": [entry]}
    if flow is not None:
        inputs["flow"] = flow
    return SimpleNamespace(
        capability="comfy.clip", inputs=inputs, piece_dir=tmp_path, out_dir=out_dir
    )


@pytest.mark.parametrize(
    ("width", "height", "length", "temporal"),
    [
        (833, 480, 49, 64),
        (1280, 704, 49, 64),
        (1280, 704, 121, 128),
        (832, 480, 64, 64),
        (832, 480, 65, 128),
    ],
)
def test_a_clip_tiles_on_amd_with_the_clip_values(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    width: int,
    height: int,
    length: int,
    temporal: int,
) -> None:
    runner = _load_runner(monkeypatch)
    monkeypatch.setenv(MARKER, "1")
    captured: list[dict[str, Any]] = []
    _stub_server(monkeypatch, captured)
    result = runner.run(_clip_request(tmp_path, width, height, length))
    generated = runner._safe_clip_size(width, height)
    graph = captured[0]
    tiled = _decode_nodes(graph, "VAEDecodeTiled")
    assert len(tiled) == 1
    assert not _decode_nodes(graph, "VAEDecode")
    latent = graph["latent"]["inputs"]
    assert (latent["width"], latent["height"]) == generated
    inputs = tiled[0]["inputs"]
    assert {key: inputs[key] for key in CLIP_VALUES} == CLIP_VALUES
    assert inputs["temporal_size"] == temporal
    assert inputs["samples"] == _pristine_clip_flow()["graph"]["decode"]["inputs"]["samples"]
    assert inputs["vae"] == _pristine_clip_flow()["graph"]["decode"]["inputs"]["vae"]
    asset = result["assets"][0]
    assert asset["properties"]["decoded_in_tiles"] is True
    assert asset["properties"]["tile_decode"] == {**CLIP_VALUES, "temporal_size": temporal}
    assert (asset["params"]["generated_width"], asset["params"]["generated_height"]) == (generated)
    assert (asset["params"]["width"], asset["params"]["height"]) == (width, height)
    lines = [f"decoding in tiles (AMD under WSL2, {generated[0]}x{generated[1]}, {length} frames)"]
    if generated != (width, height):
        lines.append(f"generated at {generated[0]}x{generated[1]} and reduced to {width}x{height}")
    assert capsys.readouterr().err == "".join(f"{line}\n" for line in lines)


def test_a_small_clip_tiles_at_the_safe_size_on_amd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _load_runner(monkeypatch)
    monkeypatch.setenv(MARKER, "1")
    captured: list[dict[str, Any]] = []
    _stub_server(monkeypatch, captured)
    result = runner.run(_clip_request(tmp_path, 832, 480, 49))
    generated = runner._safe_clip_size(832, 480)
    assert generated == (1024, 576)
    latent = captured[0]["latent"]["inputs"]
    assert (latent["width"], latent["height"]) == generated
    assert _decode_nodes(captured[0], "VAEDecodeTiled")
    assert not _decode_nodes(captured[0], "VAEDecode")
    assert result["assets"][0]["properties"]["decoded_in_tiles"] is True
    assert capsys.readouterr().err == (
        "decoding in tiles (AMD under WSL2, 1024x576, 49 frames)\n"
        "generated at 1024x576 and reduced to 832x480\n"
    )
    probe = runner.comfyclient.probe_video(tmp_path / "out" / "c1.mp4")
    assert (probe["width"], probe["height"]) == (832, 480)


@pytest.mark.parametrize(
    ("width", "height", "length"),
    [(1281, 704, 49), (1280, 705, 49), (1280, 704, 122)],
)
def test_a_clip_above_the_tested_maximum_is_refused_before_the_server(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, width: int, height: int, length: int
) -> None:
    runner = _load_runner(monkeypatch)
    monkeypatch.setenv(MARKER, "1")
    captured: list[dict[str, Any]] = []
    _stub_server(monkeypatch, captured)
    linked: list[str] = []
    client = sys.modules["facet_lib.comfyclient"]
    monkeypatch.setattr(client, "link_models", lambda req, checkout, dirs: linked.append("x"))
    with pytest.raises(RuntimeError) as refused:
        runner.run(_clip_request(tmp_path, width, height, length))
    assert str(refused.value) == (
        "runner_failed: on an AMD card under WSL2 clips are limited to 1280x704 and "
        f"121 frames (tested maximum); asked {width}x{height} and {length} frames"
    )
    assert captured == []
    assert linked == []


def test_a_clip_at_the_tested_maximum_is_not_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runner = _load_runner(monkeypatch)
    monkeypatch.setenv(MARKER, "1")
    captured: list[dict[str, Any]] = []
    _stub_server(monkeypatch, captured)
    runner.run(_clip_request(tmp_path, 1280, 704, 121))
    assert len(captured) == 1


def test_a_clip_decodes_whole_on_nvidia(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _load_runner(monkeypatch)
    monkeypatch.delenv(MARKER, raising=False)
    captured: list[dict[str, Any]] = []
    _stub_server(monkeypatch, captured)
    result = runner.run(_clip_request(tmp_path, 1280, 704, 121))
    expected = runner.comfyclient.fill(
        _pristine_clip_flow()["graph"], result["assets"][0]["params"]
    )
    assert captured[0] == expected
    assert result["assets"][0]["properties"]["decoded_in_tiles"] is False
    assert capsys.readouterr().err == ""


def test_an_own_clip_flow_is_never_rewritten_nor_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _load_runner(monkeypatch)
    monkeypatch.setenv(MARKER, "1")
    (tmp_path / "own.json").write_text(
        (FLOWS / "wan22-i2v.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    captured: list[dict[str, Any]] = []
    _stub_server(monkeypatch, captured)
    result = runner.run(_clip_request(tmp_path, 1281, 704, 122, flow="own.json"))
    assert _decode_nodes(captured[0], "VAEDecode")
    assert not _decode_nodes(captured[0], "VAEDecodeTiled")
    assert result["assets"][0]["properties"]["decoded_in_tiles"] is False
    assert capsys.readouterr().err == ""


def test_the_clip_record_marks_tiled_and_plain() -> None:
    tile_decode = _load_tile_decode()
    for frames, temporal in ((64, 64), (65, 128)):
        assert tile_decode.clip_temporal_size(frames) == temporal
    assert tile_decode.record(True, 128) == {
        "decoded_in_tiles": True,
        "tile_decode": {
            "tile_size": 256,
            "overlap": 64,
            "temporal_size": 128,
            "temporal_overlap": 8,
        },
    }
    assert tile_decode.clip_applies(832, 480, 49, True) is False
    assert tile_decode.clip_applies(833, 480, 49, True) is True
    assert tile_decode.clip_applies(832, 480, 50, True) is True
    assert tile_decode.clip_applies(1280, 704, 49, False) is False
    assert tile_decode.clip_over_limit(1280, 704, 121) is False
    assert tile_decode.clip_over_limit(1281, 704, 121) is True
    assert tile_decode.clip_over_limit(1280, 704, 122) is True
