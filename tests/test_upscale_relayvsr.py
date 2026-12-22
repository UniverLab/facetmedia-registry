"""The upscale RelayVSR X2 video path against a stubbed ComfyUI server.

A fake ``facet_lib.comfyclient`` (the real registry client with its
server calls stubbed) drives ``relayvsr_backend`` end to end: run,
verify, preview, the Apache-2.0 license record, bad outputs, multi-step
rejections, and fail-closed doctor checks. Clips are real MP4 files
written with the bundled FFmpeg binary, so ``verify`` probes actual
resolution, frame counts, and container validity beyond the exit code.

All stubbing is function-scoped: nothing here stays in ``sys.modules``
or on ``sys.path`` after a test, so later suites keep their own stubs.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tomllib
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import facetmedia
import imageio_ffmpeg
import numpy as np
import pytest
from facetmedia import record as facet_record

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "upscale"

SRC_W = 128
SRC_H = 96
SRC_FPS = 24
SRC_FRAMES = 49
OUT_W = SRC_W * 2
OUT_H = SRC_H * 2
FPS_TOLERANCE = 0.01
SUMMARY_MAX = 160
CAPABILITY = "upscale.video"


def _load_real_comfyclient() -> Any:
    """The real registry client, so probe/verify/fill stay unstubbed."""
    spec = importlib.util.spec_from_file_location(
        "facet_comfyclient_real", ROOT / "lib" / "comfyclient.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


COMFYCLIENT = _load_real_comfyclient()


class _Request:
    def __init__(self, data: dict[str, Any]) -> None:
        self.verb = str(data.get("verb", ""))
        self.capability = str(data.get("capability", ""))
        self.depth = str(data.get("depth", "quick"))
        self.inputs = dict(data.get("inputs") or {})
        self.out_dir = Path(str(data.get("out_dir", "")))
        self.piece_dir = Path(str(data.get("piece_dir", "")))
        self.assets = [Path(str(item)) for item in data.get("assets") or []]
        self._models = {str(k): Path(str(v)) for k, v in (data.get("models") or {}).items()}

    def model_path(self, model_id: str) -> Path:
        return self._models[model_id]


class _Runner:
    def __init__(self) -> None:
        self._verbs: dict[str, Any] = {}

    def verb(self, name: str) -> Any:
        def register(function: Any) -> Any:
            self._verbs[name] = function
            return function

        return register


def _load_named(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def backend(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The RelayVSR backend and the upscale runner, stubbed per test."""
    sdk = ModuleType("facet_runner_sdk")
    sdk.Request = _Request  # type: ignore[attr-defined]
    sdk.Runner = _Runner  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "facet_runner_sdk", sdk)

    package = ModuleType("facet_lib")
    package.comfyclient = COMFYCLIENT  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "facet_lib", package)
    monkeypatch.setitem(sys.modules, "facet_lib.comfyclient", COMFYCLIENT)
    monkeypatch.syspath_prepend(str(PACKAGE))

    relayvsr = _load_named("upscale_relayvsr_backend_under_test", PACKAGE / "relayvsr_backend.py")
    monkeypatch.setitem(sys.modules, "relayvsr_backend", relayvsr)
    runner = _load_named("upscale_runner_under_test", PACKAGE / "runner.py")
    return SimpleNamespace(relayvsr=relayvsr, runner=runner)


def _write_clip(path: Path, width: int, height: int, fps: int, frames: int) -> None:
    """Write a real MP4 with ``frames`` gradient frames through bundled FFmpeg."""
    exe = imageio_ffmpeg.get_ffmpeg_exe()
    shades = np.linspace(20, 230, num=frames, dtype=np.uint8)
    pictures = np.empty((frames, height, width, 3), dtype=np.uint8)
    for index, shade in enumerate(shades):
        pictures[index, :, :, 0] = shade
        pictures[index, :, :, 1] = (shades[frames - 1 - index] // 2).astype(np.uint8)
        pictures[index, :, :, 2] = 128
    done = subprocess.run(
        [
            exe,
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{width}x{height}",
            "-r",
            str(fps),
            "-i",
            "-",
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(fps),
            "-frames:v",
            str(frames),
            str(path),
        ],
        input=pictures.tobytes(),
        capture_output=True,
        check=False,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr.decode()[-500:]


@pytest.fixture()
def clip_dirs(tmp_path: Path) -> dict[str, Path]:
    src = tmp_path / "src"
    out = tmp_path / "out"
    src.mkdir()
    out.mkdir()
    _write_clip(src / "clip.mp4", SRC_W, SRC_H, SRC_FPS, SRC_FRAMES)
    _write_clip(tmp_path / "clip-2x.mp4", OUT_W, OUT_H, SRC_FPS, SRC_FRAMES)
    return {"root": tmp_path, "src": src, "out": out}


def _request(
    clip_dirs: dict[str, Path],
    assets: list[Path] | None = None,
    inputs: dict[str, Any] | None = None,
) -> _Request:
    return _Request(
        {
            "verb": "run",
            "capability": CAPABILITY,
            "inputs": inputs or {"video": "clip.mp4", "name": "clip-2x", "seed": 0, "detail": 1.0},
            "out_dir": str(clip_dirs["out"]),
            "piece_dir": str(clip_dirs["src"]),
            "assets": [str(item) for item in (assets or [])],
            "models": {},
        }
    )


def _stub_server(monkeypatch: pytest.MonkeyPatch, clip_dirs: dict[str, Path]) -> dict[str, Any]:
    """Replace server I/O; the probe/verify/fill logic stays real."""
    calls: dict[str, Any] = {}
    upscaled = (clip_dirs["root"] / "clip-2x.mp4").read_bytes()

    def fake_upload(path: Path) -> str:
        calls["uploaded"] = path.name
        return path.name

    def fake_submit(graph: dict[str, Any]) -> str:
        calls["graph"] = graph
        sampler = next(
            body
            for body in graph.values()
            if isinstance(body, dict) and body.get("class_type") == "KSampler"
        )
        assert sampler["inputs"]["steps"] == 1
        assert sampler["inputs"]["cfg"] == 1
        return "prompt-1"

    def fake_history(prompt_id: str) -> dict[str, Any]:
        assert prompt_id == "prompt-1"
        return {
            "status": {"status_str": "success", "completed": True},
            "outputs": {
                "save": {"images": [{"filename": "clip-2x.mp4", "subfolder": "", "type": "output"}]}
            },
        }

    monkeypatch.setattr(COMFYCLIENT, "upload", fake_upload)
    monkeypatch.setattr(COMFYCLIENT, "submit", fake_submit)
    monkeypatch.setattr(COMFYCLIENT, "history", fake_history)
    monkeypatch.setattr(COMFYCLIENT, "get_bytes", lambda query: upscaled)
    monkeypatch.setattr(COMFYCLIENT, "checkout", lambda manifest, fix: clip_dirs["root"])
    monkeypatch.setattr(COMFYCLIENT, "link_models", lambda req, checkout, dirs: None)
    return calls


def test_run_video_upscales_2x_with_license_and_tool_version(
    backend: Any, clip_dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _stub_server(monkeypatch, clip_dirs)
    result = backend.runner.run(_request(clip_dirs))
    assert calls["uploaded"] == "clip.mp4"
    assert result["tool"] == {"name": "Real-ESRGAN", "version": "0.3.0"}
    assert len(result["assets"]) == 1
    asset = result["assets"][0]
    assert asset["kind"] == "video"
    assert asset["mime"] == "video/mp4"
    assert asset["properties"]["width"] == OUT_W
    assert asset["properties"]["height"] == OUT_H
    assert asset["properties"]["frames"] == SRC_FRAMES
    assert asset["properties"]["bytes"] > 0
    assert asset["params"]["backend"] == "relayvsr"
    assert asset["params"]["steps"] == 1
    assert asset["params"]["cfg"] == 1
    assert asset["seed"] == 0
    assert asset["inputs"] == ["clip.mp4"]
    assert asset["license"] == {
        "model": "relayvsr-x2-unet",
        "spdx": "Apache-2.0",
        "commercial_use": True,
    }
    saved = clip_dirs["out"] / asset["file"]
    probe = COMFYCLIENT.probe_video(saved)
    assert (probe["width"], probe["height"]) == (OUT_W, OUT_H)
    assert probe["frames"] == SRC_FRAMES


def test_run_video_license_flows_into_build_record(
    backend: Any, clip_dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Apache-2.0 license survives into the core asset/license record."""
    _stub_server(monkeypatch, clip_dirs)
    result = backend.runner.run(_request(clip_dirs))
    asset = result["assets"][0]
    assert asset["license"] == {
        "model": "relayvsr-x2-unet",
        "spdx": "Apache-2.0",
        "commercial_use": True,
    }
    spec = facet_record.RecordSpec(
        facet=facetmedia.__version__,
        registry={"source": "facetmedia-registry@test", "commit": None},
        capability=CAPABILITY,
        package={"name": "upscale", "version": result["tool"]["version"]},
        tool=result["tool"],
        name=str(asset["name"]),
        kind=str(asset["kind"]),
        mime=str(asset["mime"]),
        properties=asset["properties"],
        params=asset["params"],
        seed=asset["seed"],
        models=(),
        inputs=(),
        verification={"status": "passed", "metrics": {}, "thresholds": {}, "verifier": "test"},
        license={"tools": [], "models": [dict(asset["license"])], "accepted": []},
    )
    record = facet_record.build_record(clip_dirs["out"] / asset["file"], spec)
    license_row = record["license"]
    assert isinstance(license_row, dict)
    assert license_row["models"] == [dict(asset["license"])]
    assert license_row["models"][0]["spdx"] == "Apache-2.0"
    assert license_row["commercial_use"] is True


def test_verify_video_passes_on_2x_clip(backend: Any, clip_dirs: dict[str, Path]) -> None:
    req = _request(clip_dirs, assets=[clip_dirs["root"] / "clip-2x.mp4"])
    result = backend.runner.verify(req)
    assert len(result["assets"]) == 1
    check = result["assets"][0]
    assert check["passed"] is True
    assert check["metrics"]["width"] == OUT_W
    assert check["metrics"]["height"] == OUT_H
    assert check["metrics"]["frames"] == SRC_FRAMES
    assert abs(check["metrics"]["fps"] - SRC_FPS) <= FPS_TOLERANCE


def test_verify_video_fails_on_bad_resolution(backend: Any, clip_dirs: dict[str, Path]) -> None:
    same_size = clip_dirs["root"] / "same.mp4"
    _write_clip(same_size, SRC_W, SRC_H, SRC_FPS, SRC_FRAMES)
    result = backend.runner.verify(_request(clip_dirs, assets=[same_size]))
    assert result["assets"][0]["passed"] is False


def test_verify_video_fails_on_wrong_frame_count(backend: Any, clip_dirs: dict[str, Path]) -> None:
    short = clip_dirs["root"] / "short.mp4"
    _write_clip(short, OUT_W, OUT_H, SRC_FPS, SRC_FRAMES - 24)
    result = backend.runner.verify(_request(clip_dirs, assets=[short]))
    assert result["assets"][0]["passed"] is False


def test_verify_video_fails_on_corrupt_mp4(backend: Any, clip_dirs: dict[str, Path]) -> None:
    broken = clip_dirs["root"] / "broken.mp4"
    broken.write_text("not a video container", encoding="utf-8")
    result = backend.runner.verify(_request(clip_dirs, assets=[broken]))
    check = result["assets"][0]
    assert check["passed"] is False
    assert "error" in check["metrics"]


def test_verify_video_fails_on_corrupt_source_clip(
    backend: Any, clip_dirs: dict[str, Path]
) -> None:
    (clip_dirs["src"] / "bad.mp4").write_text("not a video", encoding="utf-8")
    req = _request(
        clip_dirs,
        assets=[clip_dirs["root"] / "clip-2x.mp4"],
        inputs={"video": "bad.mp4", "name": "clip-2x"},
    )
    result = backend.runner.verify(req)
    check = result["assets"][0]
    assert check["passed"] is False
    assert "source unreadable" in check["metrics"]["error"]


def test_run_video_rejects_bad_name_and_missing_clip(
    backend: Any, clip_dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub_server(monkeypatch, clip_dirs)
    bad_name = {"video": "clip.mp4", "name": "BAD NAME!", "seed": 0, "detail": 1.0}
    with pytest.raises(ValueError, match="invalid name"):
        backend.relayvsr.run_video(_request(clip_dirs, inputs=bad_name))
    missing = {"video": "gone.mp4", "name": "clip-2x", "seed": 0, "detail": 1.0}
    with pytest.raises(FileNotFoundError, match="source video not found"):
        backend.relayvsr.run_video(_request(clip_dirs, inputs=missing))


@pytest.mark.parametrize(
    "key,value",
    [
        ("steps", 2),
        ("steps", 1.5),
        ("steps", True),
        ("steps", "abc"),
        ("cfg", 5),
        ("cfg", 1.5),
        ("cfg", True),
    ],
)
def test_run_video_rejects_multi_step_inputs(
    backend: Any,
    clip_dirs: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    key: str,
    value: Any,
) -> None:
    _stub_server(monkeypatch, clip_dirs)
    inputs = {"video": "clip.mp4", "name": "clip-2x", "seed": 0, "detail": 1.0, key: value}
    with pytest.raises(ValueError, match="single-step"):
        backend.relayvsr.run_video(_request(clip_dirs, inputs=inputs))


@pytest.mark.parametrize("bad_detail", [-0.1, 1.1, float("nan")])
def test_run_video_rejects_out_of_range_detail(
    backend: Any, clip_dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch, bad_detail: float
) -> None:
    _stub_server(monkeypatch, clip_dirs)
    inputs = {"video": "clip.mp4", "name": "clip-2x", "seed": 0, "detail": bad_detail}
    with pytest.raises(ValueError, match="outside 0..1"):
        backend.relayvsr.run_video(_request(clip_dirs, inputs=inputs))


def test_run_video_coerces_seed_and_detail_in_graph(
    backend: Any, clip_dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    expected_seed = 7
    expected_detail = 0.5
    calls = _stub_server(monkeypatch, clip_dirs)
    inputs = {
        "video": "clip.mp4",
        "name": "clip-2x",
        "seed": str(expected_seed),
        "detail": str(expected_detail),
    }
    backend.runner.run(_request(clip_dirs, inputs=inputs))
    assert calls["graph"]["sampler"]["inputs"]["seed"] == expected_seed
    assert calls["graph"]["decode"]["inputs"]["detail"] == expected_detail


@pytest.mark.parametrize(
    "sampler_inputs",
    [
        {"steps": 4, "cfg": 1, "denoise": 1},
        {"steps": 1.5, "cfg": 1, "denoise": 1},
        {"steps": True, "cfg": 1, "denoise": 1},
        {"steps": 1, "cfg": 1.5, "denoise": 1},
        {"steps": 1, "cfg": 1, "denoise": 0.5},
        {"steps": 1, "cfg": 1, "denoise": True},
    ],
)
def test_single_step_guard_rejects_multi_step_graph(
    backend: Any, sampler_inputs: dict[str, Any]
) -> None:
    graph = {"sampler": {"class_type": "KSampler", "inputs": sampler_inputs}}
    with pytest.raises(ValueError, match="(single-step|denoise)"):
        backend.relayvsr._require_single_step({"steps": 1, "cfg": 1}, graph)


def test_preview_video_matches_schema(backend: Any, clip_dirs: dict[str, Path]) -> None:
    req = _request(clip_dirs, assets=[clip_dirs["root"] / "clip-2x.mp4"])
    result = backend.runner.preview(req)
    assert len(result["assets"]) == 1
    entry = result["assets"][0]
    assert entry["file"] == "clip-2x.mp4"
    data = json.loads((clip_dirs["out"] / entry["preview"]).read_text(encoding="utf-8"))
    assert data["kind"] == "video"
    assert data["width"] == OUT_W
    assert data["height"] == OUT_H
    assert data["length"] == SRC_FRAMES
    assert data["fps"] == SRC_FPS
    assert data["seed"] == 0
    assert data["prompt"] == "upscale video 2x (relayvsr-x2) of clip"
    assert len(data["summary"]) <= SUMMARY_MAX


def test_preview_video_caps_long_summary(backend: Any, clip_dirs: dict[str, Path]) -> None:
    long_clip = clip_dirs["root"] / ("a" * 200 + ".mp4")
    long_clip.write_bytes((clip_dirs["root"] / "clip-2x.mp4").read_bytes())
    result = backend.runner.preview(_request(clip_dirs, assets=[long_clip]))
    data = json.loads((clip_dirs["out"] / result["assets"][0]["preview"]).read_text("utf-8"))
    assert len(data["summary"]) <= SUMMARY_MAX


def test_doctor_checks_fail_closed_without_models(backend: Any, clip_dirs: dict[str, Path]) -> None:
    req = _request(clip_dirs)
    checks = backend.runner.doctor(req)["checks"]
    by_name = {check["name"]: check for check in checks}
    assert by_name["relayvsr-x2-unet"]["ok"] is False
    assert by_name["relayvsr-x2-vae"]["ok"] is False
    assert by_name["relayvsr-license"]["ok"] is True
    assert by_name["single-step"]["ok"] is True


def test_doctor_license_fails_closed_when_vae_not_apache(
    backend: Any, clip_dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    real_manifest = COMFYCLIENT.manifest(PACKAGE)
    tampered = {
        **real_manifest,
        "models": [
            {**row, "spdx": "GPL-3.0", "commercial_use": False}
            if row["id"] == "relayvsr-x2-vae"
            else row
            for row in real_manifest["models"]
        ],
    }
    monkeypatch.setattr(COMFYCLIENT, "manifest", lambda path: tampered)
    checks = backend.relayvsr.doctor_checks(_request(clip_dirs))
    lic = {check["name"]: check for check in checks}["relayvsr-license"]
    assert lic["ok"] is False
    assert "relayvsr-x2-vae" in lic["detail"]


def test_runner_doctor_fails_closed_when_relayvsr_raises(
    backend: Any, clip_dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(req: Any) -> list[dict[str, Any]]:
        raise RuntimeError("boom")

    monkeypatch.setattr(backend.relayvsr, "doctor_checks", boom)
    checks = backend.runner.doctor(_request(clip_dirs))["checks"]
    row = {check["name"]: check for check in checks}["relayvsr"]
    assert row["ok"] is False
    assert "boom" in row["detail"]


def test_doctor_checks_pass_with_pinned_models(
    backend: Any, clip_dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
    models: dict[str, Path] = {}
    for row in manifest["models"]:
        if not row["id"].startswith("relayvsr-"):
            continue
        path = clip_dirs["root"] / row["id"]
        with path.open("wb") as handle:
            handle.truncate(int(row["bytes"]))
        models[row["id"]] = path
    req = _request(clip_dirs)
    req._models = dict(models)
    monkeypatch.setattr(
        COMFYCLIENT,
        "doctor_checkout",
        lambda manifest, fix: COMFYCLIENT.check("checkout", True, "stub checkout"),
    )
    checks = backend.relayvsr.doctor_checks(req)
    by_name = {check["name"]: check for check in checks}
    assert by_name["relayvsr-x2-unet"]["ok"] is True
    assert by_name["relayvsr-x2-vae"]["ok"] is True
    assert by_name["relayvsr-license"]["ok"] is True
    assert by_name["single-step"]["ok"] is True
