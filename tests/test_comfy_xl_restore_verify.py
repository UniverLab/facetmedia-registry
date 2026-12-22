"""The comfy-xl SeedVR2 restoration path: run, verify, preview and VRAM doctor.

Stands up a stub ComfyUI server (mirroring ``test_comfy_xl_cycle``) to verify
both ``comfy-xl.restore`` (degraded PNG -> Pillow-valid output with matching
size and Apache-2.0 license) and ``comfy-xl.restore-clip`` (degraded MP4 ->
``verify_video`` fps/frame-count pass), plus the 18 GB VRAM doctor gate that
refuses an 8 GB card naming the RelayVSR X2 fallback.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import facetmedia
import PIL.Image
import test_comfy_xl_cycle as cycle
from facetmedia import record as facet_record

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "comfy-xl"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
CLIP_FIXTURE = ROOT / "tests" / "fixtures" / "clip.mp4"
WIDTH = 64
HEIGHT = 48
SEED = 17
CLIP_LENGTH = 49
CLIP_FPS = 24
DEGRADED_SMALL = (32, 24)
WRONG_SIZE = (32, 32)
BAD_LENGTH = 12
SEEDVR2_MIN_VRAM_GB = 18
MIB_8GB = 8192
MIB_24GB = 24576
SEEDVR2_LICENSE = {
    "model": "seedvr2-unet",
    "spdx": "Apache-2.0",
    "commercial_use": True,
}


def _degraded_png(path: Path) -> Path:
    """Write a small blocky degraded PNG fixture beside the piece."""
    image = PIL.Image.new("RGB", DEGRADED_SMALL, (18, 28, 38))
    image.putpixel((0, 0), (240, 10, 10))
    image.save(path, format="PNG")
    return path


def _restore_entry(name: str = "restored") -> dict[str, object]:
    return {"name": name, "seed": SEED, "width": WIDTH, "height": HEIGHT}


def _restore_clip_entry(source: Path, name: str = "restored-clip") -> dict[str, object]:
    return {
        "name": name,
        "image": str(source),
        "seed": SEED,
        "width": WIDTH,
        "height": HEIGHT,
        "length": CLIP_LENGTH,
    }


def _build_record(
    path: Path, result: dict[str, Any], asset: dict[str, Any], capability: str
) -> dict[str, object]:
    """Wrap the runner asset in the core record schema to inspect provenance."""
    spec = facet_record.RecordSpec(
        facet=facetmedia.__version__,
        registry={"source": "facetmedia-registry@test", "commit": None},
        capability=capability,
        package={"name": MANIFEST["name"], "version": MANIFEST["version"]},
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
    return facet_record.build_record(path, spec)


def _fake_nvidia_smi(bin_dir: Path, output: str, code: int = 0) -> None:
    """Install an executable stub ``nvidia-smi`` ahead of PATH."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / "nvidia-smi"
    script.write_text(
        f'#!/bin/sh\nif [ "$1" = "--query-gpu=memory.total" ]; then\n'
        f'  printf "%s\\n" "{output}"\n'
        f"  exit {code}\n"
        f"fi\n"
        f'printf "GPU 0: Stub GPU\\n"\n'
        f"exit 0\n",
        encoding="utf-8",
    )
    script.chmod(0o755)


def _doctor_check(result: dict[str, Any], name: str) -> dict[str, Any]:
    matches = [
        item for item in result["checks"] if isinstance(item, dict) and item.get("name") == name
    ]
    assert len(matches) == 1, result["checks"]
    return matches[0]


def test_restore_image_runs_verifies_and_records_apache_license(tmp_path: Path) -> None:
    home, models, graph_file, stub_dir, checkout, out, url, process = cycle._server(tmp_path)
    source = _degraded_png(tmp_path / "degraded.png")
    entry = _restore_entry()
    try:
        env = cycle._environment(stub_dir, home, url)
        request = cycle._request(
            "run",
            out,
            tmp_path,
            models,
            inputs={"source": source.name, "image": [entry]},
            capability="comfy-xl.restore",
        )
        result, printed = cycle._call(stub_dir, "run", request, tmp_path, env)
        assert "degraded.png uploaded as source.png" in printed
        assert "restored.png ok" in printed
        assert result["tool"] == {"name": "ComfyUI", "version": MANIFEST["version"]}
        asset = result["assets"][0]
        output = out / "restored.png"
        assert asset["file"] == "restored.png"
        assert (asset["kind"], asset["mime"]) == ("image", "image/png")
        assert asset["license"] == SEEDVR2_LICENSE
        assert output.is_file()
        with PIL.Image.open(output) as image:
            assert image.size == (WIDTH, HEIGHT)
        record = _build_record(output, result, asset, "comfy-xl.restore")
        provenance = record["provenance"]
        assert isinstance(provenance, dict)
        assert provenance["facet"] == facetmedia.__version__
        license_row = record["license"]
        assert isinstance(license_row, dict)
        assert license_row["models"] == [SEEDVR2_LICENSE]
        assert license_row["commercial_use"] is True
        cycle._assert_links(checkout, models)
        graph = json.loads(graph_file.read_text(encoding="utf-8"))["prompt"]
        assert graph["source"]["class_type"] == "LoadImage"
        assert graph["conditioning"]["class_type"] == "SeedVR2Conditioning"
        assert graph["unet"]["inputs"]["unet_name"] == "seedvr2_3b_int8_convrot.safetensors"
        assert graph["vae"]["inputs"]["vae_name"] == "seedvr2_ema_vae_fp16.safetensors"
        assert "$" not in json.dumps(graph)
    finally:
        process.terminate()
        process.wait(timeout=10)
    _assert_restore_image_verify_and_preview(stub_dir, home, url, out, models, tmp_path, entry)


def _assert_restore_image_verify_and_preview(
    stub_dir: Path,
    home: Path,
    url: str,
    out: Path,
    models: dict[str, Path],
    tmp_path: Path,
    entry: dict[str, object],
) -> None:
    env = cycle._environment(stub_dir, home, url)
    good = out / "restored.png"
    verdict, _ = cycle._call(
        stub_dir,
        "verify",
        cycle._record_request("verify", out, tmp_path, models, (good,), entry, "comfy-xl.restore"),
        tmp_path,
        env,
    )
    assert verdict["assets"][0]["passed"] is True
    assert verdict["assets"][0]["metrics"] == {"width": WIDTH, "height": HEIGHT}
    wrong = out / "wrong.png"
    PIL.Image.new("RGB", WRONG_SIZE, (1, 2, 3)).save(wrong)
    bad_verdict, _ = cycle._call(
        stub_dir,
        "verify",
        cycle._record_request("verify", out, tmp_path, models, (wrong,), entry, "comfy-xl.restore"),
        tmp_path,
        env,
    )
    assert bad_verdict["assets"][0]["passed"] is False
    cycle._call(
        stub_dir,
        "preview",
        cycle._record_request("preview", out, tmp_path, models, (good,), entry, "comfy-xl.restore"),
        tmp_path,
        env,
    )
    preview = json.loads((out / "restored.png.preview.json").read_text(encoding="utf-8"))
    assert preview["kind"] == "image"
    assert (preview["width"], preview["height"], preview["seed"]) == (WIDTH, HEIGHT, SEED)


def test_restore_clip_runs_verifies_video_and_previews(tmp_path: Path) -> None:
    home, models, graph_file, stub_dir, checkout, out, url, process = cycle._server(tmp_path)
    source = tmp_path / "degraded.mp4"
    source.write_bytes(CLIP_FIXTURE.read_bytes())
    entry = _restore_clip_entry(source)
    try:
        env = cycle._environment(stub_dir, home, url)
        request = cycle._request(
            "run",
            out,
            tmp_path,
            models,
            inputs={"workflow": "seedvr2-video", "image": [entry]},
            capability="comfy-xl.restore-clip",
        )
        result, printed = cycle._call(stub_dir, "run", request, tmp_path, env)
        assert "degraded.mp4 uploaded as source.png" in printed
        assert "restored-clip.mp4 ok" in printed
        asset = result["assets"][0]
        output = out / "restored-clip.mp4"
        assert asset["file"] == "restored-clip.mp4"
        assert (asset["kind"], asset["mime"]) == ("video", "video/mp4")
        assert asset["license"] == SEEDVR2_LICENSE
        assert output.read_bytes() == CLIP_FIXTURE.read_bytes()
        cycle._assert_links(checkout, models)
        graph = json.loads(graph_file.read_text(encoding="utf-8"))["prompt"]
        assert graph["source"]["class_type"] == "LoadVideo"
        assert graph["components"]["class_type"] == "GetVideoComponents"
        assert graph["video"]["class_type"] == "CreateVideo"
        assert graph["save"]["class_type"] == "SaveVideo"
        assert "$" not in json.dumps(graph)
    finally:
        process.terminate()
        process.wait(timeout=10)
    _assert_restore_clip_verify_and_preview(stub_dir, home, url, out, models, tmp_path, entry)


def _assert_restore_clip_verify_and_preview(
    stub_dir: Path,
    home: Path,
    url: str,
    out: Path,
    models: dict[str, Path],
    tmp_path: Path,
    entry: dict[str, object],
) -> None:
    env = cycle._environment(stub_dir, home, url)
    good = out / "restored-clip.mp4"
    verdict, _ = cycle._call(
        stub_dir,
        "verify",
        cycle._record_request(
            "verify", out, tmp_path, models, (good,), entry, "comfy-xl.restore-clip"
        ),
        tmp_path,
        env,
    )
    row = verdict["assets"][0]
    assert row["passed"] is True
    assert row["verifier"] == "ffmpeg"
    assert row["metrics"]["fps"] == CLIP_FPS
    assert row["metrics"]["frames"] == CLIP_LENGTH
    bad_entry = {**entry, "length": BAD_LENGTH}
    bad_verdict, _ = cycle._call(
        stub_dir,
        "verify",
        cycle._record_request(
            "verify", out, tmp_path, models, (good,), bad_entry, "comfy-xl.restore-clip"
        ),
        tmp_path,
        env,
    )
    assert bad_verdict["assets"][0]["passed"] is False
    cycle._call(
        stub_dir,
        "preview",
        cycle._record_request(
            "preview", out, tmp_path, models, (good,), entry, "comfy-xl.restore-clip"
        ),
        tmp_path,
        env,
    )
    preview = json.loads((out / "restored-clip.mp4.preview.json").read_text(encoding="utf-8"))
    assert preview["kind"] == "video"
    assert (preview["length"], preview["fps"]) == (CLIP_LENGTH, CLIP_FPS)


def test_doctor_refuses_8gb_gpu_and_names_relayvsr_fallback(tmp_path: Path) -> None:
    home = tmp_path / "home"
    stub_dir = cycle._stub_sdk(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    fake_bin = tmp_path / "bin"
    _fake_nvidia_smi(fake_bin, str(MIB_8GB))
    env = {
        **cycle._environment(stub_dir, home, "http://127.0.0.1:9"),
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
    }
    request = {**cycle._request("doctor", out, tmp_path, {}), "depth": "quick"}
    result, _ = cycle._call(stub_dir, "doctor", request, tmp_path, env)
    check = _doctor_check(result, "restore_vram")
    assert check["ok"] is False
    assert f"{SEEDVR2_MIN_VRAM_GB} GB" in check["detail"]
    assert "RelayVSR" in check["detail"]
    assert "RelayVSR" in check["fix"]


def test_doctor_accepts_24gb_gpu_for_seedvr2(tmp_path: Path) -> None:
    home = tmp_path / "home"
    stub_dir = cycle._stub_sdk(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    fake_bin = tmp_path / "bin"
    _fake_nvidia_smi(fake_bin, str(MIB_24GB))
    env = {
        **cycle._environment(stub_dir, home, "http://127.0.0.1:9"),
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
    }
    request = {**cycle._request("doctor", out, tmp_path, {}), "depth": "quick"}
    result, _ = cycle._call(stub_dir, "doctor", request, tmp_path, env)
    check = _doctor_check(result, "restore_vram")
    assert check["ok"] is True
    assert check["fix"] == ""


def test_doctor_fails_closed_when_nvidia_smi_fails(tmp_path: Path) -> None:
    home = tmp_path / "home"
    stub_dir = cycle._stub_sdk(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    fake_bin = tmp_path / "bin"
    _fake_nvidia_smi(fake_bin, "", code=1)
    env = {
        **cycle._environment(stub_dir, home, "http://127.0.0.1:9"),
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
    }
    request = {**cycle._request("doctor", out, tmp_path, {}), "depth": "quick"}
    result, _ = cycle._call(stub_dir, "doctor", request, tmp_path, env)
    check = _doctor_check(result, "restore_vram")
    assert check["ok"] is False
    assert "RelayVSR" in check["detail"]
    assert "RelayVSR" in check["fix"]


def test_unknown_restore_workflow_fails_before_server_starts(tmp_path: Path) -> None:
    stub_dir = cycle._stub_sdk(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    request = cycle._request(
        "run",
        out,
        tmp_path,
        {},
        inputs={"workflow": "seedvr2-unknown", "image": [_restore_entry()]},
        capability="comfy-xl.restore",
    )
    input_path = tmp_path / "bad-restore.json"
    input_path.write_text(json.dumps(request), encoding="utf-8")
    done = subprocess.run(
        [
            sys.executable,
            str(PACKAGE / "runner.py"),
            "run",
            "--input",
            str(input_path),
            "--result",
            str(tmp_path / "bad-restore-result.json"),
        ],
        env={**os.environ, "PYTHONPATH": str(stub_dir)},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode != 0
    assert "unknown workflow" in done.stderr
    assert not (tmp_path / "bad-restore-result.json").exists()
