"""The 14B clips in two servers: stage graphs, handoff order and cleanup.

The runner builds two graphs from each 14B flow (high-noise half with
``SaveLatent``, low-noise half with ``LoadLatent``), starts its own ComfyUI
process per stage, moves the latent between them, and deletes it after. A
flow a person gives through ``flow`` is never split, and neither is any
other comfy-xl clip flow.
"""

from __future__ import annotations

import importlib.util
import json
import os
import platform
import sys
import tomllib
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import PIL.Image
import pytest
from facet_registry import ROOT

PACKAGE = ROOT / "packages" / "comfy-xl"
FLOWS = PACKAGE / "flows"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
CLIP_FIXTURE = ROOT / "tests" / "fixtures" / "clip.mp4"
#: The total job timeout of the timeout test, and the two stages it covers.
TIMEOUT_S = 100.0
TWO_STAGES = 2
SPLIT_FLOWS = ("wan22-i2v-14b", "wan22-i2v-14b-fast")
ENTRY = {
    "name": "bosque-niebla",
    "image": "primer-cuadro.png",
    "prompt": "Fog drifting slowly between the pine trees at dawn",
    "seed": 7,
    "width": 640,
    "height": 384,
    "length": 49,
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


def _load_split(monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, ModuleType]:
    """Import the split module by file path, with the stub SDK in place."""
    spec_lib = importlib.util.spec_from_file_location(
        "comfyclient_split", ROOT / "lib" / "comfyclient.py"
    )
    assert spec_lib is not None and spec_lib.loader is not None
    comfyclient = importlib.util.module_from_spec(spec_lib)
    spec_lib.loader.exec_module(comfyclient)
    facet_lib = ModuleType("facet_lib")
    facet_lib.comfyclient = comfyclient  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "facet_runner_sdk", _stub_runner_sdk())
    monkeypatch.setitem(sys.modules, "facet_lib", facet_lib)
    monkeypatch.setitem(sys.modules, "facet_lib.comfyclient", comfyclient)
    spec = importlib.util.spec_from_file_location(
        "split_two_servers", PACKAGE / "split_two_servers.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Registered before exec: dataclasses resolves its annotations through sys.modules,
    # and the runner's own `import split_two_servers` then reuses this instance.
    monkeypatch.setitem(sys.modules, "split_two_servers", module)
    spec.loader.exec_module(module)
    return module, comfyclient


def _flow(name: str) -> dict[str, Any]:
    return json.loads((FLOWS / f"{name}.json").read_text(encoding="utf-8"))


def _filled(client: ModuleType, flow: dict[str, Any]) -> dict[str, Any]:
    return dict(client.values(flow, dict(ENTRY)))


@pytest.mark.parametrize("name", SPLIT_FLOWS)
def test_stage1_keeps_the_high_noise_half_and_saves_the_latent(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    split, client = _load_split(monkeypatch)
    flow = _flow(name)
    stage = split.build_stage1(flow["graph"], "split-uid")
    assert set(stage) == (set(flow["graph"]) - {"sampler_low", "decode", "video", "save"}) | {
        "save_latent"
    }
    assert stage["save_latent"] == {
        "class_type": "SaveLatent",
        "inputs": {"samples": ["sampler_high", 0], "filename_prefix": "split-uid"},
    }
    assert stage["sampler_high"] == flow["graph"]["sampler_high"]
    filled = client.fill(stage, _filled(client, flow))
    assert "$" not in json.dumps(filled)


@pytest.mark.parametrize("name", SPLIT_FLOWS)
def test_stage2_loads_the_latent_and_keeps_the_low_sampler(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    split, client = _load_split(monkeypatch)
    flow = _flow(name)
    stage = split.build_stage2(flow["graph"], "split-uid_00001_.latent")
    assert set(stage) == (set(flow["graph"]) - {"sampler_high"}) | {"load_latent"}
    assert stage["load_latent"] == {
        "class_type": "LoadLatent",
        "inputs": {"latent": "split-uid_00001_.latent"},
    }
    assert stage["sampler_low"]["inputs"]["latent_image"] == ["load_latent", 0]
    full = client.fill(flow["graph"], _filled(client, flow))
    filled = client.fill(stage, _filled(client, flow))
    assert "$" not in json.dumps(filled)
    for key, value in full["sampler_low"]["inputs"].items():
        if key != "latent_image":
            assert filled["sampler_low"]["inputs"][key] == value, key


def test_only_the_14b_package_flows_split(monkeypatch: pytest.MonkeyPatch) -> None:
    split, _ = _load_split(monkeypatch)
    assert split.is_split_run("comfy-xl.clip", False, "wan22-i2v-14b") is True
    assert split.is_split_run("comfy-xl.clip", False, "wan22-i2v-14b-fast") is True
    assert split.is_split_run("comfy-xl.clip", True, "wan22-i2v-14b") is False
    assert split.is_split_run("comfy-xl.clip", False, "ltx-2.5") is False
    assert split.is_split_run("comfy-xl.still", False, "wan22-i2v-14b") is False


def test_the_stage_server_uses_the_manifest_launch(monkeypatch: pytest.MonkeyPatch) -> None:
    split, _ = _load_split(monkeypatch)
    for name in ("WSL_DISTRO_NAME", "WSL_INTEROP", split.AMD_MARKER_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(platform, "release", lambda: "6.8.0-generic")
    assert split.launch_argv(MANIFEST, 8188) == [
        "python",
        "main.py",
        "--listen",
        "127.0.0.1",
        "--port",
        "8188",
        "--disable-pinned-memory",
    ]
    assert split.health_url(MANIFEST, 8188) == "http://127.0.0.1:8188/system_stats"


def test_the_stage_server_adds_the_machine_extras_on_amd_wsl2(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    split, _ = _load_split(monkeypatch)
    monkeypatch.setattr(platform, "release", lambda: "6.6-microsoft-standard-WSL2")
    monkeypatch.setenv(split.AMD_MARKER_ENV, "1")
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    monkeypatch.delenv("WSL_INTEROP", raising=False)
    argv = split.launch_argv(MANIFEST, 8189)
    assert "--reserve-vram" in argv and "2" in argv
    assert "--disable-smart-memory" in argv
    assert argv.count("--disable-smart-memory") == 1


class _Launcher:
    """A stage server process that only records: the seam the tests fake."""

    def __init__(self, events: list[tuple[str, Any]]) -> None:
        self._events = events
        self._ports = iter((8188, 8189))
        self.active = 0
        self.peak = 0

    def free_port(self) -> int:
        return next(self._ports)

    def start(self, argv: list[str], env: dict[str, str], cwd: Path) -> SimpleNamespace:
        self._events.append(("start", list(argv), cwd))
        self.active += 1
        self.peak = max(self.peak, self.active)
        return SimpleNamespace(argv=argv, env=env, cwd=cwd)

    def wait_healthy(self, url: str) -> None:
        self._events.append(("healthy", url))

    def stop(self, proc: SimpleNamespace) -> None:
        self._events.append(("stop", proc.argv))
        self.active -= 1


class _Server:
    """ComfyUI as the stages see it: it records, writes the latent, and serves the clip."""

    def __init__(
        self,
        events: list[tuple[str, Any]],
        checkout: Path,
        fail_on: int = 0,
        interrupt_on: int = 0,
    ) -> None:
        self._events = events
        self._checkout = checkout
        self._fail_on = fail_on
        self._interrupt_on = interrupt_on
        self.calls = 0

    def submit(self, graph: dict[str, Any]) -> str:
        self.calls += 1
        self._events.append(("submit", self.calls, os.environ.get("FACET_SERVER_URL")))
        if self.calls == self._fail_on:
            raise RuntimeError("ComfyUI rejected the flow: bad latent")
        for body in graph.values():
            if isinstance(body, dict) and body.get("class_type") == "SaveLatent":
                prefix = str(body["inputs"]["filename_prefix"])
                folder = self._checkout / "output" / "latents"
                folder.mkdir(parents=True, exist_ok=True)
                (folder / f"{prefix}_00001_.latent").write_bytes(b"latent")
        return f"prompt-{self.calls}"

    def history(self, prompt_id: str, timeout_s: float = 0.0) -> dict[str, Any]:
        self._events.append(("history", prompt_id, timeout_s))
        if self.calls == self._interrupt_on:
            raise KeyboardInterrupt
        return {"status": {"status_str": "success", "completed": True}, "outputs": {}}

    def images(self, history: dict[str, Any]) -> list[dict[str, Any]]:
        self._events.append(("images", history))
        return [{"filename": "clip.mp4", "subfolder": "", "type": "output"}]


def _context(
    monkeypatch: pytest.MonkeyPatch,
    split: ModuleType,
    client: ModuleType,
    tmp_path: Path,
    events: list[tuple[str, Any]],
    timeout_s: float = 900.0,
    **server_kwargs: Any,
) -> tuple[Any, _Launcher]:
    monkeypatch.delenv("FACET_SERVER_URL", raising=False)
    server = _Server(events, tmp_path, **server_kwargs)
    monkeypatch.setattr(client, "submit", server.submit)
    monkeypatch.setattr(client, "history", server.history)
    monkeypatch.setattr(client, "images", server.images)
    launcher = _Launcher(events)
    ctx = split.Context(
        manifest=MANIFEST, checkout=tmp_path, launcher=launcher, timeout_s=timeout_s
    )
    return ctx, launcher


def test_the_first_process_stops_before_the_second_starts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    split, client = _load_split(monkeypatch)
    events: list[tuple[str, Any]] = []
    ctx, launcher = _context(monkeypatch, split, client, tmp_path, events)
    flow = _flow("wan22-i2v-14b")
    found = split.run_split_clip(_filled(client, flow), flow, ctx)
    assert found == [{"filename": "clip.mp4", "subfolder": "", "type": "output"}]
    kinds = [kind for kind, *_ in events]
    assert kinds == [
        "start",
        "healthy",
        "submit",
        "history",
        "stop",
        "start",
        "healthy",
        "submit",
        "history",
        "stop",
        "images",
    ]
    assert launcher.peak == 1
    assert events[2][2] == "http://127.0.0.1:8188"
    assert events[7][2] == "http://127.0.0.1:8189"
    assert "FACET_SERVER_URL" not in os.environ
    assert list(tmp_path.rglob("*.latent")) == []


def test_the_total_timeout_covers_both_stages(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    split, client = _load_split(monkeypatch)
    events: list[tuple[str, Any]] = []
    ctx, _ = _context(monkeypatch, split, client, tmp_path, events, timeout_s=TIMEOUT_S)
    flow = _flow("wan22-i2v-14b-fast")
    split.run_split_clip(_filled(client, flow), flow, ctx)
    budgets = [args for kind, *args in events if kind == "history"]
    assert len(budgets) == TWO_STAGES
    assert budgets[0][1] <= TIMEOUT_S
    assert 0.0 <= budgets[1][1] < budgets[0][1]


def test_a_stage1_failure_names_the_stage(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    split, client = _load_split(monkeypatch)
    events: list[tuple[str, Any]] = []
    ctx, _ = _context(monkeypatch, split, client, tmp_path, events, fail_on=1)
    flow = _flow("wan22-i2v-14b")
    with pytest.raises(RuntimeError, match=r"stage 1 of 2 \(high noise\).*bad latent"):
        split.run_split_clip(_filled(client, flow), flow, ctx)
    assert [kind for kind, *_ in events].count("start") == 1
    assert [kind for kind, *_ in events][-1] == "stop"
    assert list(tmp_path.rglob("*.latent")) == []


def test_a_stage2_failure_names_the_stage_and_removes_the_latent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    split, client = _load_split(monkeypatch)
    events: list[tuple[str, Any]] = []
    ctx, _ = _context(monkeypatch, split, client, tmp_path, events, fail_on=2)
    flow = _flow("wan22-i2v-14b")
    with pytest.raises(RuntimeError, match=r"stage 2 of 2 \(low noise\).*bad latent"):
        split.run_split_clip(_filled(client, flow), flow, ctx)
    assert [kind for kind, *_ in events].count("stop") == TWO_STAGES
    assert list(tmp_path.rglob("*.latent")) == []


def test_an_interrupt_removes_the_latent_and_stops_the_server(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    split, client = _load_split(monkeypatch)
    events: list[tuple[str, Any]] = []
    ctx, launcher = _context(monkeypatch, split, client, tmp_path, events, interrupt_on=2)
    flow = _flow("wan22-i2v-14b")
    with pytest.raises(KeyboardInterrupt):
        split.run_split_clip(_filled(client, flow), flow, ctx)
    assert launcher.active == 0
    assert list(tmp_path.rglob("*.latent")) == []


def _load_runner(monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, ModuleType, ModuleType]:
    """Import the comfy-xl runner by file path, with the stub SDK in place."""
    _, client = _load_split(monkeypatch)
    spec = importlib.util.spec_from_file_location("comfy_xl_runner", PACKAGE / "runner.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # The runner imports split_two_servers itself: patch the instance it holds.
    return module, sys.modules["split_two_servers"], client


def test_the_run_records_the_split_and_prints_each_stage(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner, split, client = _load_runner(monkeypatch)
    out = tmp_path / "out"
    out.mkdir()
    piece = tmp_path / "piece"
    piece.mkdir()
    source = piece / "primer-cuadro.png"
    PIL.Image.new("RGB", (64, 48), (12, 34, 56)).save(source)
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    events: list[tuple[str, Any]] = []
    server = _Server(events, checkout)
    monkeypatch.setattr(client, "checkout", lambda manifest, pull_fix: checkout)
    monkeypatch.setattr(client, "link_models", lambda req, checkout_dir, dirs: None)
    monkeypatch.setattr(client, "upload", lambda path: "primer-cuadro.png")
    monkeypatch.setattr(client, "submit", server.submit)
    monkeypatch.setattr(client, "history", server.history)
    monkeypatch.setattr(client, "images", server.images)
    monkeypatch.setattr(client, "get_bytes", lambda path, timeout=60.0: CLIP_FIXTURE.read_bytes())
    monkeypatch.setattr(split, "_DEFAULT_LAUNCHER", _Launcher(events))
    monkeypatch.delenv("FACET_SERVER_URL", raising=False)
    req = SimpleNamespace(
        capability="comfy-xl.clip",
        inputs={
            "workflow": "wan22-i2v-14b",
            "image": [
                {
                    "name": "bosque-niebla",
                    "image": "primer-cuadro.png",
                    "prompt": "Fog drifting slowly between the pine trees at dawn",
                    "seed": 7,
                }
            ],
        },
        out_dir=out,
        piece_dir=piece,
        assets=[],
        model_path=lambda model_id: tmp_path / f"{model_id}.safetensors",
    )
    result = runner.run(req)
    asset = result["assets"][0]
    assert asset["params"]["split_in_two_servers"] is True
    assert (out / "bosque-niebla.mp4").is_file()
    err = capsys.readouterr().err
    assert "stage 1 of 2 (high noise)" in err
    assert "stage 2 of 2 (low noise)" in err
    assert list(checkout.rglob("*.latent")) == []


def test_the_real_launcher_stops_its_own_process_group(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    split, _ = _load_split(monkeypatch)
    launcher = split._ProcessLauncher()
    assert launcher.free_port() > 0
    proc = launcher.start(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        dict(os.environ),
        tmp_path,
    )
    try:
        assert proc.poll() is None
    finally:
        launcher.stop(proc)
    assert proc.poll() is not None
