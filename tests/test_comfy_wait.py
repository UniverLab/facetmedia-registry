"""The ComfyUI wait grows with the work asked; the runner never sends a run it refuses.

The runner is loaded by file path with the stub SDK in place, as the edit-flow
tests do. Flow parameters are the shipped defaults, so no model is needed.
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

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "comfy"
FLOW_WAN = json.loads((PACKAGE / "flows" / "wan22-i2v.json").read_text(encoding="utf-8"))
CLIP = "comfy.clip"
STILL = "comfy.still"
EDIT = "comfy.edit"
STILL_WAIT_S = 900.0
DEFAULT_STEPS = 20
SEVEN_STEPS = 7
CLIP_WAIT_S = 2020.0
PER_WORK_S = 2.0
BASE_WAIT_S = 60.0
FLOW_STILL: dict[str, Any] = {"params": {"width": 1344, "height": 768, "steps": 4}}
FLOW_CLIP: dict[str, Any] = {"params": {"width": 1280, "height": 704, "steps": 20, "length": 49}}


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
    spec = importlib.util.spec_from_file_location("comfy_runner_wait", PACKAGE / "runner.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_still_waits_the_900_second_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = _load_runner(monkeypatch)
    assert runner._wait_seconds(STILL, FLOW_STILL, {"width": 1344, "height": 768}) == STILL_WAIT_S


def test_a_still_counts_one_frame_even_with_a_length(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = _load_runner(monkeypatch)
    wait = runner._wait_seconds(STILL, FLOW_STILL, {"length": 121, "steps": 50})
    assert wait == STILL_WAIT_S


def test_the_reported_clip_waits_2020_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = _load_runner(monkeypatch)
    # 49 frames * 20 steps * (1280 * 704) / (1280 * 704) = 980 units; 60 + 2 * 980.
    assert runner._wait_seconds(CLIP, FLOW_CLIP, {}) == CLIP_WAIT_S


def test_a_longer_clip_keeps_the_flow_steps_and_counts_its_length(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = _load_runner(monkeypatch)
    assert runner._wait_seconds(CLIP, FLOW_CLIP, {"length": 121}) == BASE_WAIT_S + PER_WORK_S * (
        121 * 20
    )


def test_a_huge_request_is_refused_above_the_10800_second_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = _load_runner(monkeypatch)
    huge = {"length": 121, "steps": 50, "width": 2048, "height": 2048}
    with pytest.raises(ValueError, match="above the 10800 s limit") as raised:
        runner._wait_seconds(CLIP, FLOW_CLIP, huge)
    assert "ask for fewer frames or steps or a smaller size" in str(raised.value)


def test_a_small_clip_wait_covers_the_generated_area(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runner = _load_runner(monkeypatch)
    PIL.Image.new("RGB", (960, 576), (12, 34, 56)).save(tmp_path / "frame.png")
    entry: dict[str, Any] = {
        "name": "c1",
        "prompt": "fog",
        "seed": 7,
        "image": str(tmp_path / "frame.png"),
        "width": 640,
        "height": 384,
    }
    req = SimpleNamespace(capability=CLIP, piece_dir=tmp_path)
    requested = runner._size_clip(req, FLOW_WAN, [entry], {})
    assert requested == [(640, 384)]
    planned = [runner.comfyclient.values(FLOW_WAN, entry)]
    assert (planned[0]["width"], planned[0]["height"]) == (960, 576)
    # 49 frames * 20 steps at 960x576 against the 1280x704 reference unit.
    assert runner._wait_seconds(CLIP, FLOW_WAN, planned[0]) == BASE_WAIT_S + PER_WORK_S * (
        49 * 20 * 960 * 576 / (1280 * 704)
    )


def test_missing_or_non_numeric_values_count_as_the_flow_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = _load_runner(monkeypatch)
    assert runner._wait_seconds(CLIP, FLOW_CLIP, {"steps": "x", "length": None}) == CLIP_WAIT_S
    assert runner._wait_seconds(CLIP, FLOW_CLIP, {"width": "wide", "height": True}) == CLIP_WAIT_S


def test_a_boolean_is_not_a_number_for_the_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = _load_runner(monkeypatch)
    assert runner._number({"steps": True}, {"steps": DEFAULT_STEPS}, "steps") == DEFAULT_STEPS
    assert runner._number({"steps": 7}, {"steps": DEFAULT_STEPS}, "steps") == SEVEN_STEPS


def _still_request(tmp_path: Path, entry: dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(
        capability=STILL,
        inputs={"image": [{"name": "wait-check", "prompt": "a lamp", **entry}]},
        out_dir=tmp_path,
        piece_dir=tmp_path,
    )


def test_run_refuses_a_huge_request_before_anything_is_submitted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runner = _load_runner(monkeypatch)

    def no_submit(_graph: dict[str, Any]) -> str:
        raise AssertionError("a refused request must never reach ComfyUI")

    monkeypatch.setattr(runner.comfyclient, "submit", no_submit)
    huge = {"steps": 100_000, "width": 2048, "height": 2048}
    with pytest.raises(ValueError, match="above the 10800 s limit"):
        runner.run(_still_request(tmp_path, huge))


def test_run_passes_the_computed_wait_to_history(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runner = _load_runner(monkeypatch)
    waited: list[float] = []

    def record_history(_prompt_id: str, timeout_s: float = 0.0) -> dict[str, Any]:
        waited.append(timeout_s)
        return {}

    monkeypatch.setattr(runner.comfyclient, "submit", lambda _graph: "prompt-1")
    monkeypatch.setattr(runner.comfyclient, "history", record_history)
    monkeypatch.setattr(runner.comfyclient, "images", lambda _entry: [])
    monkeypatch.setattr(runner.comfyclient, "link_models", lambda *_args: None)
    monkeypatch.setattr(runner.comfyclient, "checkout", lambda *_args: {})
    runner.run(_still_request(tmp_path, {}))
    assert waited == [STILL_WAIT_S]
