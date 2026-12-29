"""The shared ComfyUI client, unit-tested without a server or a checkout.

The lib loads by file path so the test never imports the registry tooling.
HTTP helpers are observed through a fake ``open_url``/``urlopen`` that
captures the joined URL; the video probe is stubbed to fixed metrics.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import tomllib
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_lib() -> object:
    spec = importlib.util.spec_from_file_location("comfyclient", ROOT / "lib" / "comfyclient.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


comfyclient = _load_lib()

BASE = "http://127.0.0.1:8188"
PROMPT_ID = "stub-prompt"
#: One knob override per sampling value, for the merge and fill tests.
OVERRIDE_STEPS = 12
OVERRIDE_CFG = 2
OVERRIDE_SHIFT = 5


class _JsonResponse:
    """A context manager yielding a readable JSON body, like ``urlopen``."""

    def __init__(self, payload: object):
        self._body = io.BytesIO(json.dumps(payload).encode())

    def __enter__(self) -> io.BytesIO:
        return self._body

    def __exit__(self, *args: object) -> bool:
        return False


class _Req:
    def __init__(self, models: dict[str, Path]):
        self._models = models

    def model_path(self, model_id: str) -> Path:
        return self._models[model_id]


def _manifest_dict(rev: str = "3c1b7a17fdf239d35ce98cc777756f572d089795") -> dict[str, object]:
    return {
        "name": "comfy",
        "version": "0.1.0",
        "tool_name": "ComfyUI",
        "engine": {"server": {"rev": rev}},
        "models": [{"id": "m1", "bytes": 3}],
    }


def test_fill_replaces_placeholders_and_keeps_types() -> None:
    graph = {"a": "$prompt", "b": ["$seed", 2, {"c": "$prompt"}], "d": 7}
    assert comfyclient.fill(graph, {"prompt": "cup", "seed": 7}) == {
        "a": "cup",
        "b": [7, 2, {"c": "cup"}],
        "d": 7,
    }


def test_fill_missing_key_raises() -> None:
    with pytest.raises(ValueError, match="the flow needs seed"):
        comfyclient.fill({"a": "$seed"}, {"prompt": "cup"})


def test_placeholders_collects_every_key() -> None:
    graph = {"a": "$prompt", "b": ["$seed", {"c": "$prompt"}], "d": 1}
    assert comfyclient.placeholders(graph) == {"prompt", "seed"}


def test_values_merges_params_first_then_entry() -> None:
    flow = {"params": {"steps": 8, "seed": 1}, "graph": {"a": ["$steps", "$seed", "$prompt"]}}
    assert comfyclient.values(flow, {"seed": 7, "prompt": "cup"}) == {
        "steps": 8,
        "seed": 7,
        "prompt": "cup",
    }


def test_values_unknown_key_raises() -> None:
    flow = {"params": {"steps": 8}, "graph": {"a": "$steps"}}
    with pytest.raises(ValueError, match="unknown keys"):
        comfyclient.values(flow, {"nope": 1})


def _flow(name: str, package: str = "comfy") -> dict[str, object]:
    """One shipped flow, read as the runner reads it."""
    return json.loads((ROOT / "packages" / package / "flows" / f"{name}.json").read_text())


def test_values_keeps_the_flow_defaults_a_knob_override_does_not_touch() -> None:
    flow = _flow("z-image-turbo")
    merged = comfyclient.values(flow, {"steps": 12, "sampler": "uni_pc"})
    assert (merged["steps"], merged["sampler"]) == (12, "uni_pc")
    assert (merged["cfg"], merged["scheduler"], merged["shift"]) == (1, "simple", 3)
    # The merge is a copy: the flow's own params stay as shipped.
    params = flow["params"]
    assert isinstance(params, dict)
    assert (params["steps"], params["sampler"]) == (8, "res_multistep")


def test_values_override_reaches_the_filled_graph() -> None:
    flow = _flow("z-image-turbo")
    merged = comfyclient.values(
        flow,
        {
            "prompt": "cup",
            "name": "still",
            "steps": OVERRIDE_STEPS,
            "cfg": OVERRIDE_CFG,
            "sampler": "euler",
            "scheduler": "euler_ancestral",
            "shift": OVERRIDE_SHIFT,
        },
    )
    graph = comfyclient.fill(flow["graph"], merged)
    sampler = graph["sampler"]["inputs"]
    assert sampler["steps"] == OVERRIDE_STEPS
    assert sampler["cfg"] == OVERRIDE_CFG
    assert sampler["sampler_name"] == "euler"
    assert sampler["scheduler"] == "euler_ancestral"
    assert graph["model"]["inputs"]["shift"] == OVERRIDE_SHIFT


def test_values_rejects_a_knob_the_selected_flow_does_not_carry() -> None:
    flow = _flow("flux2-klein-4b")
    for knob in ("scheduler", "shift"):
        with pytest.raises(ValueError, match="unknown keys"):
            comfyclient.values(flow, {knob: "simple"})


def test_error_detail_extracts_the_exception_message() -> None:
    status = {
        "status_str": "error",
        "messages": [["execution_error", {"exception_message": "OOM"}, {"x": 1}]],
    }
    assert comfyclient.error_detail(status) == "OOM"


def test_error_detail_without_an_error_returns_the_status() -> None:
    status: dict[str, object] = {"status_str": "error", "messages": []}
    assert comfyclient.error_detail(status) == status


def test_images_raises_on_a_failed_job_with_its_message() -> None:
    history = {
        "status": {
            "status_str": "error",
            "messages": [["execution_error", {"exception_message": "OOM"}]],
        },
        "outputs": {},
    }
    with pytest.raises(RuntimeError, match="OOM"):
        comfyclient.images(history)


def test_images_returns_the_outputs_of_a_finished_job() -> None:
    image = {"filename": "still.png", "subfolder": "", "type": "output"}
    history = {"status": {"status_str": "success"}, "outputs": {"save": {"images": [image]}}}
    assert comfyclient.images(history) == [image]


def test_images_raises_when_a_finished_job_has_no_image() -> None:
    with pytest.raises(RuntimeError, match="without an image"):
        comfyclient.images({"status": {"status_str": "success"}, "outputs": {}})


def test_submit_posts_the_graph_to_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_open(url: str, payload: object = None, timeout: float = 30.0) -> _JsonResponse:
        seen["url"] = url
        seen["payload"] = payload
        return _JsonResponse({"prompt_id": PROMPT_ID})

    monkeypatch.setattr(comfyclient, "open_url", fake_open)
    monkeypatch.setenv("FACET_SERVER_URL", BASE + "/")
    assert comfyclient.submit({"1": {"class_type": "Empty"}}) == PROMPT_ID
    assert seen["url"] == f"{BASE}/prompt"
    assert seen["payload"] == {"prompt": {"1": {"class_type": "Empty"}}}


def test_history_polls_history_id(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def fake_open(url: str, payload: object = None, timeout: float = 30.0) -> _JsonResponse:
        seen.append(url)
        entry = {"status": {"completed": True, "status_str": "success"}, "outputs": {}}
        return _JsonResponse({PROMPT_ID: entry})

    monkeypatch.setattr(comfyclient, "open_url", fake_open)
    monkeypatch.setenv("FACET_SERVER_URL", BASE)
    assert comfyclient.history(PROMPT_ID)["status"]["status_str"] == "success"
    assert seen == [f"{BASE}/history/{PROMPT_ID}"]


DONE_AT_S = 1500.0


class _FakeClock:
    """A clock that only moves when the poll sleeps, so no real time passes."""

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _finishing_at(monkeypatch: pytest.MonkeyPatch, clock: _FakeClock, done_at: float) -> None:
    """A server whose job completes once the fake clock reaches ``done_at``."""

    def fake_open(url: str, payload: object = None, timeout: float = 30.0) -> _JsonResponse:
        if clock.now < done_at:
            return _JsonResponse({})
        entry = {"status": {"completed": True, "status_str": "success"}, "outputs": {}}
        return _JsonResponse({PROMPT_ID: entry})

    monkeypatch.setattr(comfyclient, "open_url", fake_open)
    monkeypatch.setattr(comfyclient.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(comfyclient.time, "sleep", clock.sleep)
    monkeypatch.setenv("FACET_SERVER_URL", BASE)


def test_history_honours_a_longer_timeout_s(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _FakeClock()
    _finishing_at(monkeypatch, clock, done_at=DONE_AT_S)
    answer = comfyclient.history(PROMPT_ID, timeout_s=2000.0)
    assert answer["status"]["status_str"] == "success"
    assert clock.now >= DONE_AT_S


def test_history_gives_up_at_the_default_900_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _FakeClock()
    _finishing_at(monkeypatch, clock, done_at=1500.0)
    with pytest.raises(RuntimeError, match="did not finish within 900 s"):
        comfyclient.history(PROMPT_ID)
    assert clock.now == pytest.approx(900.0, abs=comfyclient.HISTORY_POLL_S)


def test_history_names_the_seconds_it_waited(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _FakeClock()
    _finishing_at(monkeypatch, clock, done_at=5000.0)
    with pytest.raises(RuntimeError, match="did not finish within 2020 s"):
        comfyclient.history(PROMPT_ID, timeout_s=2020.0)


def test_upload_posts_the_file_to_upload_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}
    source = tmp_path / "frame.png"
    source.write_bytes(b"pixels")

    def fake_urlopen(request: object, timeout: float = 60.0) -> _JsonResponse:
        assert isinstance(request, urllib.request.Request)
        seen["url"] = request.full_url
        seen["body"] = request.data
        return _JsonResponse({"name": "frame.png", "subfolder": "", "type": "input"})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("FACET_SERVER_URL", BASE)
    assert comfyclient.upload(source) == "frame.png"
    assert seen["url"] == f"{BASE}/upload/image"
    assert isinstance(seen["body"], bytes) and b"pixels" in seen["body"]


def test_get_bytes_reads_from_the_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def fake_open(url: str, payload: object = None, timeout: float = 30.0) -> _JsonResponse:
        seen.append(url)
        response = _JsonResponse({})
        response._body = io.BytesIO(b"bytes")
        return response

    monkeypatch.setattr(comfyclient, "open_url", fake_open)
    monkeypatch.setenv("FACET_SERVER_URL", BASE)
    assert comfyclient.get_bytes("/view?filename=still.png") == b"bytes"
    assert seen == [f"{BASE}/view?filename=still.png"]


def test_server_url_prefers_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACET_SERVER_URL", BASE + "/")
    assert comfyclient.server_url() == BASE
    monkeypatch.delenv("FACET_SERVER_URL")
    assert comfyclient.server_url() == comfyclient.DEFAULT_SERVER_URL


def test_manifest_and_tool_parse_the_package_toml(tmp_path: Path) -> None:
    (tmp_path / "package.toml").write_text(
        'name = "comfy"\nversion = "0.1.0"\ntool_name = "ComfyUI"\n[engine.server]\nrev = "abc"\n',
        encoding="utf-8",
    )
    manifest = comfyclient.manifest(tmp_path)
    assert manifest["name"] == "comfy"
    assert comfyclient.tool(manifest) == {"name": "ComfyUI", "version": "0.1.0"}


def test_flow_loads_the_named_graph(tmp_path: Path) -> None:
    flows = tmp_path / "flows"
    flows.mkdir()
    (flows / "z.json").write_text('{"graph": {}, "params": {"a": 1}}', encoding="utf-8")
    assert comfyclient.flow(flows, "z") == {"graph": {}, "params": {"a": 1}}


def test_server_dir_derives_from_models_home_and_rev(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FACET_MODELS", "/srv/a/very/long/facet/home/models/direct")
    directory = comfyclient.server_dir(_manifest_dict())
    assert directory == Path("/srv/a/very/long/facet/home/servers/comfy/0.1.0/3c1b7a17fdf2")


def test_checkout_missing_main_raises_with_the_fix(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="facet pull comfy"):
        comfyclient.checkout(_manifest_dict(), "facet pull comfy")


def test_link_models_symlinks_and_refreshes(tmp_path: Path) -> None:
    source = tmp_path / "models" / "m1.bin"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"m")
    checkout = tmp_path / "checkout"
    stale = checkout / "models" / "diffusion_models" / "m1.bin"
    stale.parent.mkdir(parents=True)
    stale.write_text("stale", encoding="utf-8")
    comfyclient.link_models(_Req({"m1": source}), checkout, {"m1": "models/diffusion_models"})
    assert stale.is_symlink()
    assert stale.resolve() == source.resolve()


def test_verify_video_passes_on_matching_metrics(monkeypatch: pytest.MonkeyPatch) -> None:
    metrics = {"width": 1280, "height": 704, "fps": 24.0, "frames": 49}
    monkeypatch.setattr(comfyclient, "probe_video", lambda path: metrics)
    thresholds = {"width": 1280, "height": 704, "fps": 24, "frames": 49}
    verdict = comfyclient.verify_video(Path("clip.mp4"), thresholds, 0.01)
    assert verdict["passed"] is True
    assert verdict["metrics"] == metrics
    assert verdict["verifier"] == "ffmpeg"


@pytest.mark.parametrize(
    "metrics",
    [
        {"width": 640, "height": 704, "fps": 24.0, "frames": 49},
        {"width": 1280, "height": 704, "fps": 12.0, "frames": 49},
        {"width": 1280, "height": 704, "fps": 24.0, "frames": 25},
    ],
)
def test_verify_video_fails_on_width_fps_and_frames(
    monkeypatch: pytest.MonkeyPatch, metrics: dict[str, object]
) -> None:
    monkeypatch.setattr(comfyclient, "probe_video", lambda path: metrics)
    thresholds = {"width": 1280, "height": 704, "fps": 24, "frames": 49}
    verdict = comfyclient.verify_video(Path("clip.mp4"), thresholds, 0.01)
    assert verdict["passed"] is False
    assert verdict["thresholds"] == thresholds


def test_verify_video_reports_a_probe_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(path: Path) -> dict[str, object]:
        raise ValueError("no stream")

    monkeypatch.setattr(comfyclient, "probe_video", fail)
    thresholds = {"width": 1280, "height": 704, "fps": 24, "frames": 49}
    verdict = comfyclient.verify_video(Path("clip.mp4"), thresholds, 0.01)
    assert verdict["passed"] is False
    assert verdict["metrics"] == {"error": "no stream"}


def test_doctor_licenses_lists_each_model_id_with_its_tier() -> None:
    manifest = {
        "models": [
            {"id": "flux3-klein-unet", "spdx": "FLUX-Kommunity-NC", "commercial_use": False},
            {"id": "flux3-klein-vae", "spdx": "FLUX-Kommunity-NC", "commercial_use": False},
            {"id": "flux2-klein-unet", "spdx": "Apache-2.0", "commercial_use": True},
        ]
    }
    verdict = comfyclient.doctor_licenses(manifest)
    assert verdict["name"] == "licenses"
    # A cap is information: the check passes and says what the cap is.
    assert verdict["ok"] is True
    assert "flux3-klein-unet" in verdict["detail"]
    assert "flux3-klein-vae" in verdict["detail"]
    assert "FLUX-Kommunity-NC" in verdict["detail"]
    assert "$5M" in verdict["detail"]
    assert "flux2-klein-4b" in verdict["detail"]
    assert verdict["fix"] == ""
    assert "flux2-klein-unet" not in verdict["detail"]


def test_doctor_licenses_takes_the_package_capped_fix() -> None:
    manifest = {
        "models": [{"id": "ltx25-unet", "spdx": "LTX-2.x-Community", "commercial_use": False}]
    }
    default = comfyclient.doctor_licenses(manifest)
    assert "$5M" in default["detail"]
    verdict = comfyclient.doctor_licenses(manifest, capped_fix="cap is US$10M/yr")
    assert verdict["ok"] is True
    assert "cap is US$10M/yr" in verdict["detail"]
    assert "ltx25-unet" in verdict["detail"]


def test_doctor_licenses_passes_when_every_model_is_uncapped() -> None:
    manifest = {"models": [{"id": "m1", "spdx": "Apache-2.0", "commercial_use": True}]}
    verdict = comfyclient.doctor_licenses(manifest)
    assert verdict["ok"] is True
    assert verdict["fix"] == ""


def test_check_marks_failures_with_their_fix() -> None:
    assert comfyclient.check("gpu", True, "ok") == {
        "name": "gpu",
        "ok": True,
        "detail": "ok",
        "fix": "",
    }
    failed = comfyclient.check("gpu", False, "missing", "install it")
    assert failed["fix"] == "install it"


def test_healthy_reports_2xx_only(monkeypatch: pytest.MonkeyPatch) -> None:
    class Response:
        def __init__(self, status: int):
            self.status = status

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *args: object) -> bool:
            return False

    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout: Response(200))
    assert comfyclient.healthy(f"{BASE}/system_stats") is True
    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout: Response(500))
    assert comfyclient.healthy(f"{BASE}/system_stats") is False

    def fail(url: object, timeout: float = 2.0) -> object:
        raise OSError("down")

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    assert comfyclient.healthy(f"{BASE}/system_stats") is False


def test_doctor_models_counts_bytes_from_the_manifest(tmp_path: Path) -> None:
    full = tmp_path / "full.bin"
    full.write_bytes(b"123")
    short = tmp_path / "short.bin"
    short.write_bytes(b"1")
    manifest = {
        "models": [
            {"id": "full", "bytes": 3},
            {"id": "short", "bytes": 3},
            {"id": "gone", "bytes": 3},
        ]
    }
    verdict = comfyclient.doctor_models(_Req({"full": full, "short": short}), manifest, "pull it")
    assert verdict["ok"] is False
    assert verdict["fix"] == "pull it"
    assert "full" not in verdict["detail"]
    assert "short" in verdict["detail"] and "gone" in verdict["detail"]
    matched = comfyclient.doctor_models(
        _Req({"full": full}), {"models": [{"id": "full", "bytes": 3}]}, "x"
    )
    assert matched["ok"] is True


def test_doctor_checkout_needs_main_py(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("FACET_MODELS", str(home / "models" / "direct"))
    manifest = _manifest_dict()
    assert comfyclient.doctor_checkout(manifest, "pull it")["ok"] is False
    target = comfyclient.server_dir(manifest)
    target.mkdir(parents=True)
    (target / "main.py").write_text("x", encoding="utf-8")
    assert comfyclient.doctor_checkout(manifest, "pull it")["ok"] is True


def _package_manifest(package: str) -> dict[str, object]:
    return tomllib.loads((ROOT / "packages" / package / "package.toml").read_text())


def _allowed(package: str) -> list[str]:
    manifest = _package_manifest(package)
    models = manifest["models"]
    assert isinstance(models, list)
    return comfyclient.model_files(manifest)


def _filled(flow: dict[str, object]) -> dict[str, object]:
    params = flow.get("params")
    base = dict(params) if isinstance(params, dict) else {}
    graph = flow.get("graph")
    assert isinstance(graph, dict)
    return {**base, **{key: f"<{key}>" for key in comfyclient.placeholders(graph)}}


def test_model_files_lists_the_manifest_basenames_deduped() -> None:
    manifest = {
        "models": [
            {"id": "a", "path": "dir-one/first.safetensors"},
            {"id": "b", "path": "dir-two/first.safetensors"},
            {"id": "c", "path": "dir-one/second.safetensors"},
        ]
    }
    assert comfyclient.model_files(manifest) == ["first.safetensors", "second.safetensors"]


def test_model_inputs_skips_the_sampler_name() -> None:
    graph = {
        "unet": {"inputs": {"unet_name": "model.safetensors"}},
        "sampler": {"inputs": {"sampler_name": "euler"}},
    }
    assert comfyclient.model_inputs(graph) == [("unet_name", "model.safetensors")]


def test_check_models_accepts_every_shipped_flow() -> None:
    for package in ("comfy", "comfy-xl"):
        allowed = _allowed(package)
        for name in (ROOT / "packages" / package / "flows").glob("*.json"):
            flow = json.loads(name.read_text())
            comfyclient.check_models(flow["graph"], _filled(flow), allowed)


def test_check_models_resolves_a_placeholder() -> None:
    allowed = ["model.safetensors", "other.safetensors"]
    graph = {"unet": {"inputs": {"unet_name": "$unet"}}}
    comfyclient.check_models(graph, {"unet": "model.safetensors"}, allowed)
    with pytest.raises(ValueError, match="ajeno.safetensors"):
        comfyclient.check_models(graph, {"unet": "ajeno.safetensors"}, allowed)


def test_check_models_rejects_a_foreign_file_and_lists_the_allowed() -> None:
    allowed = ["first.safetensors", "second.safetensors"]
    graph = {"unet": {"inputs": {"unet_name": "ajeno.safetensors"}}}
    with pytest.raises(ValueError) as caught:
        comfyclient.check_models(graph, {}, allowed)
    message = str(caught.value)
    assert "ajeno.safetensors" in message
    assert "first.safetensors, second.safetensors" in message


def test_check_models_rejects_a_non_string_model() -> None:
    graph = {"lora": {"inputs": {"lora_name": ["lora", 0]}}}
    with pytest.raises(ValueError, match="lora_name"):
        comfyclient.check_models(graph, {}, ["model.safetensors"])


def test_custom_flow_reads_the_package_shape(tmp_path: Path) -> None:
    path = tmp_path / "own.json"
    path.write_text('{"about": "own", "params": {"steps": 3}, "graph": {}}', encoding="utf-8")
    assert comfyclient.custom_flow(path)["params"] == {"steps": 3}


def test_custom_flow_without_params_reads(tmp_path: Path) -> None:
    path = tmp_path / "own.json"
    path.write_text('{"graph": {}}', encoding="utf-8")
    assert comfyclient.custom_flow(path)["graph"] == {}


@pytest.mark.parametrize(
    "body",
    ["[1, 2]", '{"params": {}}', '{"graph": [], "params": {}}', '{"graph": {}, "params": []}'],
)
def test_custom_flow_rejects_a_non_dict_shape(tmp_path: Path, body: str) -> None:
    path = tmp_path / "own.json"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match="flow"):
        comfyclient.custom_flow(path)


def test_custom_flow_rejects_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="cannot read"):
        comfyclient.custom_flow(tmp_path / "missing.json")


def test_flow_digest_is_the_sha256(tmp_path: Path) -> None:
    path = tmp_path / "own.json"
    path.write_bytes(b"{}")
    assert comfyclient.flow_digest(path) == hashlib.sha256(b"{}").hexdigest()


class _FlowReq:
    def __init__(self, piece_dir: Path, flow: str):
        self.piece_dir = piece_dir
        self.inputs = {"flow": flow}


def test_flow_path_resolves_relative_to_the_piece(tmp_path: Path) -> None:
    assert comfyclient.flow_path(_FlowReq(tmp_path, "own.json")) == tmp_path / "own.json"
    absolute = tmp_path / "own.json"
    assert comfyclient.flow_path(_FlowReq(tmp_path, str(absolute))) == absolute


def test_doctor_server_reports_the_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(comfyclient, "healthy", lambda url: True)
    monkeypatch.setenv("FACET_SERVER_URL", BASE)
    verdict = comfyclient.doctor_server()
    assert verdict == {
        "name": "server",
        "ok": True,
        "detail": f"{BASE}/system_stats answers",
        "fix": "",
    }


@pytest.fixture(autouse=True)
def _amd_wsl2_guard_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Existing history tests run off WSL2 (this machine may be WSL2); guard tests switch it on."""
    monkeypatch.setattr(comfyclient, "_is_wsl2", lambda: False)


class _FakeSock:
    def close(self) -> None:
        pass


class _EventStream:
    """The websocket of a job: each ``(at_s, message)`` is delivered once the clock reaches it."""

    def __init__(self, clock: _FakeClock, events: list[tuple[float, dict[str, object]]]) -> None:
        self._clock = clock
        self._events = sorted(events, key=lambda event: event[0])

    def recv(self, ws: object, timeout: float) -> str | None:
        if self._events and self._events[0][0] <= self._clock.now:
            return json.dumps(self._events.pop(0)[1])
        return None


def _event(kind: str) -> dict[str, object]:
    return {"type": kind, "data": {"prompt_id": PROMPT_ID, "value": 1, "max": 20}}


def _job(
    monkeypatch: pytest.MonkeyPatch,
    clock: _FakeClock,
    events: list[tuple[float, dict[str, object]]],
    done_at: float,
    amd: bool = True,
) -> None:
    """An AMD-under-WSL2 server (or not) whose job completes at ``done_at`` on the fake clock."""
    stream = _EventStream(clock, events)

    def fake_open(url: str, payload: object = None, timeout: float = 30.0) -> _JsonResponse:
        if clock.now < done_at:
            return _JsonResponse({})
        entry = {"status": {"completed": True, "status_str": "success"}, "outputs": {}}
        return _JsonResponse({PROMPT_ID: entry})

    monkeypatch.setattr(comfyclient, "_is_amd_wsl2", lambda: amd)
    monkeypatch.setattr(comfyclient, "_ws_connect", lambda url: comfyclient._Ws(_FakeSock()))
    monkeypatch.setattr(comfyclient, "_ws_recv_text", stream.recv)
    monkeypatch.setattr(comfyclient, "open_url", fake_open)
    monkeypatch.setattr(comfyclient.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(comfyclient.time, "sleep", clock.sleep)
    monkeypatch.setenv("FACET_SERVER_URL", BASE)


def test_a_job_silent_for_300_seconds_after_progress_stops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _FakeClock()
    _job(monkeypatch, clock, [(0.0, _event("progress"))], done_at=5000.0)
    with pytest.raises(RuntimeError, match="stopped advancing after 300 s") as error:
        comfyclient.history(PROMPT_ID, timeout_s=2000.0)
    assert clock.now == pytest.approx(300.0, abs=comfyclient.HISTORY_POLL_S)
    assert "smaller size or fewer frames" in str(error.value)
    assert "close other programs that use the card" in str(error.value)
    assert "On AMD under WSL2 a full card can hang the process" in str(error.value)
    assert "stop the hung ComfyUI server process" in str(error.value)


def test_a_job_silent_for_600_seconds_while_loading_then_progressing_is_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _FakeClock()
    _job(monkeypatch, clock, [(600.0, _event("progress"))], done_at=700.0)
    answer = comfyclient.history(PROMPT_ID, timeout_s=2000.0)
    assert answer["status"]["status_str"] == "success"


def test_a_job_that_sends_an_event_every_299_seconds_is_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _FakeClock()
    events = [(299.0 * step, _event("progress")) for step in range(6)]
    _job(monkeypatch, clock, events, done_at=1600.0)
    answer = comfyclient.history(PROMPT_ID, timeout_s=2000.0)
    assert answer["status"]["status_str"] == "success"


def test_an_event_for_another_prompt_does_not_reset_the_silence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _FakeClock()
    other = {"type": "progress", "data": {"prompt_id": "someone-else", "value": 1, "max": 2}}
    _job(monkeypatch, clock, [(0.0, _event("progress")), (200.0, other)], done_at=5000.0)
    with pytest.raises(RuntimeError, match="stopped advancing after 300 s"):
        comfyclient.history(PROMPT_ID, timeout_s=2000.0)


def test_off_amd_wsl2_a_silent_job_only_hits_the_total_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _FakeClock()
    _job(monkeypatch, clock, [(0.0, _event("progress"))], done_at=5000.0, amd=False)
    with pytest.raises(RuntimeError, match="did not finish within 900 s") as error:
        comfyclient.history(PROMPT_ID)
    assert "stopped advancing" not in str(error.value)
    assert clock.now == pytest.approx(900.0, abs=comfyclient.HISTORY_POLL_S)


def test_is_amd_wsl2_reads_the_card_name_under_wsl2(monkeypatch: pytest.MonkeyPatch) -> None:
    stats = {"devices": [{"name": "AMD Radeon RX 7900 XTX [native]", "type": "cuda"}]}
    monkeypatch.setattr(comfyclient, "_is_wsl2", lambda: True)
    monkeypatch.setattr(comfyclient, "get_json", lambda path, timeout=30.0: stats)
    assert comfyclient._is_amd_wsl2() is True
    monkeypatch.setattr(comfyclient, "get_json", lambda path, timeout=30.0: {"devices": []})
    assert comfyclient._is_amd_wsl2() is False


def test_is_amd_wsl2_is_false_off_wsl2_without_asking_the_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def must_not_ask(path: str, timeout: float = 30.0) -> object:
        raise AssertionError("the server must not be asked off WSL2")

    monkeypatch.setattr(comfyclient, "_is_wsl2", lambda: False)
    monkeypatch.setattr(comfyclient, "get_json", must_not_ask)
    assert comfyclient._is_amd_wsl2() is False


def test_take_frame_reads_one_whole_server_frame() -> None:
    buffer = bytearray(b"\x81\x05hello\x81\x03ab")
    assert comfyclient._take_frame(buffer) == (1, b"hello")
    assert comfyclient._take_frame(buffer) is None
    assert comfyclient._take_frame(bytearray(b"\x81\x05hel")) is None
    long_frame = bytearray(b"\x81\x7e" + (200).to_bytes(2, "big") + b"x" * 200)
    assert comfyclient._take_frame(long_frame) == (1, b"x" * 200)


def test_a_later_executing_event_restarts_the_clock_after_sampling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _FakeClock()
    events = [(0.0, _event("progress")), (250.0, _event("executing"))]
    _job(monkeypatch, clock, events, done_at=5000.0)
    with pytest.raises(RuntimeError, match="stopped advancing after 300 s"):
        comfyclient.history(PROMPT_ID, timeout_s=2000.0)
    assert clock.now == pytest.approx(550.0, abs=comfyclient.HISTORY_POLL_S)


def _submit_world(
    monkeypatch: pytest.MonkeyPatch, amd: bool
) -> tuple[list[str], list[dict[str, object]]]:
    """A server for ``submit``: websocket and request order, and every body posted."""
    order: list[str] = []
    bodies: list[dict[str, object]] = []

    def fake_open(url: str, payload: object = None, timeout: float = 30.0) -> _JsonResponse:
        if payload is not None:
            order.append("post")
            bodies.append(payload)  # type: ignore[arg-type]
            return _JsonResponse({"prompt_id": PROMPT_ID})
        return _JsonResponse({})

    def fake_connect(url: str) -> object:
        order.append(url)
        return comfyclient._Ws(_FakeSock())

    monkeypatch.setattr(comfyclient, "_is_amd_wsl2", lambda: amd)
    monkeypatch.setattr(comfyclient, "_ws_connect", fake_connect)
    monkeypatch.setattr(comfyclient, "open_url", fake_open)
    monkeypatch.setenv("FACET_SERVER_URL", BASE)
    comfyclient._PENDING_WATCHES.clear()
    return order, bodies


def test_on_amd_wsl2_the_websocket_opens_before_the_request_with_the_same_client_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order, bodies = _submit_world(monkeypatch, amd=True)
    assert comfyclient.submit({"1": {}}) == PROMPT_ID
    assert order[0].startswith("ws://127.0.0.1:8188/ws?clientId=")
    assert order[1] == "post"
    client_id = order[0].split("clientId=")[1]
    assert bodies == [{"prompt": {"1": {}}, "client_id": client_id}]
    assert PROMPT_ID in comfyclient._PENDING_WATCHES


def test_off_amd_wsl2_the_request_is_the_bare_graph_and_no_websocket_opens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order, bodies = _submit_world(monkeypatch, amd=False)
    assert comfyclient.submit({"1": {}}) == PROMPT_ID
    assert order == ["post"]
    assert bodies == [{"prompt": {"1": {}}}]
    assert comfyclient._PENDING_WATCHES == {}


def test_on_an_amd_machine_the_gpu_checks_do_not_ask_for_the_nvidia_driver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(comfyclient, "nvidia_smi", lambda *args: None)
    monkeypatch.setattr(comfyclient, "_amd_card_without_nvidia_smi", lambda: True)
    monkeypatch.setattr(comfyclient, "healthy", lambda url: False)
    gpu = comfyclient.doctor_gpu()
    free = comfyclient.doctor_gpu_free()
    assert gpu["ok"] is True and "NVIDIA driver" not in json.dumps(gpu)
    assert free["ok"] is True and "AMD" in free["detail"]


def test_without_nvidia_smi_and_without_an_amd_card_the_gpu_check_still_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(comfyclient, "nvidia_smi", lambda *args: None)
    monkeypatch.setattr(comfyclient, "_amd_card_without_nvidia_smi", lambda: False)
    monkeypatch.setattr(comfyclient, "healthy", lambda url: False)
    assert comfyclient.doctor_gpu()["ok"] is False
    assert comfyclient.doctor_gpu()["fix"] == "install the NVIDIA driver"
    assert comfyclient.doctor_gpu_free()["ok"] is False


def test_the_amd_check_reads_kfd_dxg_or_the_amd_vendor_in_sysfs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    drm = tmp_path / "card0" / "device"
    drm.mkdir(parents=True)
    (drm / "vendor").write_text("0x1002\n")

    def fake_path(value: str) -> Path:
        if value == "/sys/class/drm":
            return tmp_path
        return tmp_path / "absent" / value.lstrip("/")

    monkeypatch.setattr(comfyclient, "Path", fake_path)
    monkeypatch.delenv("HSA_ENABLE_DXG_DETECTION", raising=False)
    assert comfyclient._amd_card_without_nvidia_smi() is True
    (drm / "vendor").write_text("0x10de\n")
    assert comfyclient._amd_card_without_nvidia_smi() is False
    monkeypatch.setenv("HSA_ENABLE_DXG_DETECTION", "1")
    assert comfyclient._amd_card_without_nvidia_smi() is True


def test_dev_dxg_alone_does_not_make_a_machine_amd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """WSL2 with an NVIDIA card has /dev/dxg too: only facet's own AMD variable counts."""
    monkeypatch.delenv("HSA_ENABLE_DXG_DETECTION", raising=False)
    (tmp_path / "dxg").write_text("")
    monkeypatch.setattr(comfyclient, "Path", lambda value: tmp_path / "nothing-here" / value[1:])
    assert comfyclient._amd_card_without_nvidia_smi() is False


def test_doctor_models_names_an_unaccepted_licence_model_without_failing(tmp_path: Path) -> None:
    present = tmp_path / "present.bin"
    present.write_bytes(b"123")
    manifest = {
        "models": [
            {"id": "present", "bytes": 3},
            {"id": "flux-like", "bytes": 3, "requires_acceptance": True},
        ]
    }
    verdict = comfyclient.doctor_models(_Req({"present": present}), manifest, "pull it")
    assert verdict["ok"] is True
    assert "1 model(s) present" in verdict["detail"]
    assert "not downloaded, licence not accepted yet: flux-like" in verdict["detail"]


def test_doctor_models_still_fails_for_a_missing_plain_model_or_a_wrong_size(
    tmp_path: Path,
) -> None:
    short = tmp_path / "short.bin"
    short.write_bytes(b"1")
    manifest = {
        "models": [
            {"id": "short", "bytes": 3, "requires_acceptance": True},
            {"id": "gone", "bytes": 3},
        ]
    }
    verdict = comfyclient.doctor_models(_Req({"short": short}), manifest, "pull it")
    assert verdict["ok"] is False
    assert "short: 1 of 3 bytes" in verdict["detail"] and "gone: missing" in verdict["detail"]
