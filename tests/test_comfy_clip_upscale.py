"""Small wan22 clips generate at the safe size and reduce to the size asked.

Below 552960 pixels (960x576) a wan22 render stains, so the runner generates
at the grown size and reduces the MP4 afterwards with FFmpeg scale-to-cover
and a centred crop. The record carries both sizes, and the file ends at
exactly the requested size, never stretched.
"""

from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import PIL.Image
import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "comfy"
FIXTURE = ROOT / "tests" / "fixtures" / "clip.mp4"
CLIP = "comfy.clip"
FLOW_CLIP: dict[str, Any] = {"params": {"width": 1280, "height": 704, "steps": 20, "length": 49}}
BASE_WAIT_S = 60.0
PER_WORK_S = 2.0
REFERENCE_PIXELS = 1280 * 704


def _load_runner(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec_lib = importlib.util.spec_from_file_location(
        "comfyclient", ROOT / "lib" / "comfyclient.py"
    )
    assert spec_lib is not None and spec_lib.loader is not None
    comfyclient = importlib.util.module_from_spec(spec_lib)
    spec_lib.loader.exec_module(comfyclient)
    facet_lib = ModuleType("facet_lib")
    facet_lib.comfyclient = comfyclient  # type: ignore[attr-defined]
    sdk = ModuleType("facet_runner_sdk")

    class _Runner:
        def verb(self, _name: str) -> Any:
            return lambda function: function

        def main(self) -> None:
            return None

    class _Request:
        pass

    sdk.Runner = _Runner  # type: ignore[attr-defined]
    sdk.Request = _Request  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "facet_runner_sdk", sdk)
    monkeypatch.setitem(sys.modules, "facet_lib", facet_lib)
    monkeypatch.setitem(sys.modules, "facet_lib.comfyclient", comfyclient)
    spec = importlib.util.spec_from_file_location("comfy_runner_upscale", PACKAGE / "runner.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _stub_server(
    monkeypatch: pytest.MonkeyPatch,
    captured: list[dict[str, Any]],
    waited: list[float],
) -> None:
    """A ComfyUI that records the graph and timeout and serves the lab clip."""
    client = sys.modules["facet_lib.comfyclient"]
    monkeypatch.setattr(client, "checkout", lambda manifest, pull_fix: Path("/tmp/checkout"))
    monkeypatch.setattr(client, "link_models", lambda req, checkout, dirs: None)
    monkeypatch.setattr(client, "upload", lambda path: "uploaded.png")

    def submit(graph: dict[str, Any]) -> str:
        captured.append(graph)
        return "prompt-1"

    monkeypatch.setattr(client, "submit", submit)

    def history(prompt_id: str, timeout_s: float = 0.0) -> dict[str, Any]:
        waited.append(timeout_s)
        return {}

    monkeypatch.setattr(client, "history", history)
    monkeypatch.setattr(
        client,
        "images",
        lambda history: [{"filename": "out.mp4", "subfolder": "", "type": "output"}],
    )
    monkeypatch.setattr(client, "get_bytes", lambda query, timeout=60.0: FIXTURE.read_bytes())


def _clip_request(
    tmp_path: Path, source_size: tuple[int, int], width: int, height: int
) -> SimpleNamespace:
    PIL.Image.new("RGB", source_size, (12, 34, 56)).save(tmp_path / "frame.png")
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    entry = {
        "name": "c1",
        "prompt": "fog drifting",
        "seed": 7,
        "image": "frame.png",
        "width": width,
        "height": height,
    }
    return SimpleNamespace(
        capability=CLIP,
        inputs={"image": [entry]},
        piece_dir=tmp_path,
        out_dir=out_dir,
    )


@pytest.mark.parametrize(
    ("width", "height", "generated"),
    [
        (640, 384, (960, 576)),
        (832, 512, (960, 640)),
        (480, 480, (768, 768)),
        (1280, 704, (1280, 704)),
        (960, 576, (960, 576)),
    ],
)
def test_the_safe_size_grows_small_clips_to_the_safe_area(
    monkeypatch: pytest.MonkeyPatch, width: int, height: int, generated: tuple[int, int]
) -> None:
    runner = _load_runner(monkeypatch)
    assert runner._safe_clip_size(width, height) == generated


def test_a_custom_flow_is_never_grown(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runner = _load_runner(monkeypatch)
    PIL.Image.new("RGB", (832, 480), (12, 34, 56)).save(tmp_path / "frame.png")
    entry: dict[str, Any] = {
        "name": "c1",
        "prompt": "fog",
        "seed": 7,
        "image": str(tmp_path / "frame.png"),
        "width": 832,
        "height": 480,
    }
    req = SimpleNamespace(capability=CLIP, piece_dir=tmp_path)
    requested = runner._size_clip(req, FLOW_CLIP, [entry], {"flow": "own.json"})
    assert requested == [(832, 480)]
    assert (entry["width"], entry["height"]) == (832, 480)


def test_the_reduce_filter_covers_then_crops_centred(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runner = _load_runner(monkeypatch)
    command = runner._reduce_command(tmp_path / "in.mp4", tmp_path / "out.mp4", 641, 385)
    flag = command.index("-vf") + 1
    assert command[flag] == ("scale=641:385:force_original_aspect_ratio=increase,crop=641:385")
    assert "-c:v" in command and "libx264" in command
    assert "-pix_fmt" in command and "yuv420p" in command
    assert "-r" in command and "24" in command


def test_a_reduce_ends_at_the_exact_non_multiple_size(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Even dimensions: H.264 with yuv420p cannot code the odd 641x385, so the
    # file-exactness case uses the even non-multiple 642x386 (the odd size is
    # only asserted at the filter-argument level above).
    runner = _load_runner(monkeypatch)
    clip = tmp_path / "clip.mp4"
    shutil.copy(FIXTURE, clip)
    runner._reduce_clip(clip, 642, 386)
    probe = runner.comfyclient.probe_video(clip)
    assert (probe["width"], probe["height"], probe["frames"]) == (642, 386, 49)
    assert probe["fps"] == pytest.approx(24.0)


def test_a_small_clip_generates_safe_and_reduces(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _load_runner(monkeypatch)
    captured: list[dict[str, Any]] = []
    waited: list[float] = []
    _stub_server(monkeypatch, captured, waited)
    result = runner.run(_clip_request(tmp_path, (960, 576), 640, 384))
    latent = captured[0]["latent"]["inputs"]
    assert (latent["width"], latent["height"]) == (960, 576)
    expected = BASE_WAIT_S + PER_WORK_S * (49 * 20 * 960 * 576 / REFERENCE_PIXELS)
    assert waited == [pytest.approx(expected)]
    assert capsys.readouterr().err == "generated at 960x576 and reduced to 640x384\n"
    asset = result["assets"][0]
    generated = (asset["params"]["generated_width"], asset["params"]["generated_height"])
    assert generated == (960, 576)
    assert (asset["params"]["width"], asset["params"]["height"]) == (640, 384)
    assert (asset["properties"]["width"], asset["properties"]["height"]) == (640, 384)
    probe = runner.comfyclient.probe_video(tmp_path / "out" / "c1.mp4")
    assert (probe["width"], probe["height"], probe["frames"]) == (640, 384, 49)
    assert probe["fps"] == pytest.approx(24.0)


def test_a_full_size_clip_writes_no_line_and_keeps_its_bytes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _load_runner(monkeypatch)
    captured: list[dict[str, Any]] = []
    waited: list[float] = []
    _stub_server(monkeypatch, captured, waited)
    result = runner.run(_clip_request(tmp_path, (1280, 704), 1280, 704))
    latent = captured[0]["latent"]["inputs"]
    assert (latent["width"], latent["height"]) == (1280, 704)
    assert capsys.readouterr().err == ""
    asset = result["assets"][0]
    generated = (asset["params"]["generated_width"], asset["params"]["generated_height"])
    assert generated == (1280, 704)
    assert (asset["params"]["width"], asset["params"]["height"]) == (1280, 704)
    assert (tmp_path / "out" / "c1.mp4").read_bytes() == FIXTURE.read_bytes()
