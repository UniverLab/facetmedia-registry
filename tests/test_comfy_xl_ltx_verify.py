"""The LTX-2.5 clip tier: run, verify, preview, the licence record and doctor's VRAM check.

The run reuses the cycle test's stub ComfyUI server; the doctor checks put a
fake ``nvidia-smi`` first on PATH so each VRAM tier is answered exactly.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import PIL.Image
import pytest
from test_comfy_xl_cycle import (
    CLIP_FIXTURE,
    HEIGHT,
    WIDTH,
    _assert_links,
    _call,
    _clip_entry,
    _environment,
    _request,
    _server,
    _stage_environment,
    _stage_graphs,
    _stub_sdk,
)

LTX_FLOW = "ltx-2.5"
VIDEO_FPS = 24
LTX_UNET = "ltx-2.5-22b-distilled-transformer-bf16.safetensors"
LTX_TERMS = "https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2_x"
CLIP_CAPABILITY = "comfy-xl.clip"


def _fake_smi(folder: Path, line: str, code: int = 0) -> None:
    """A nvidia-smi that prints ``line`` for the memory query and exits ``code``."""
    folder.mkdir()
    smi = folder / "nvidia-smi"
    smi.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        f'  *memory.total*) printf "%s\\n" "{line}"; exit {code} ;;\n'
        '  *) echo "GPU 0: stub" ;;\n'
        "esac\n",
        encoding="utf-8",
    )
    smi.chmod(0o755)


def _doctor_checks(tmp_path: Path, line: str, code: int = 0) -> list[dict[str, object]]:
    """Run the doctor verb at quick depth with the fake GPU; return its checks."""
    stub_dir = _stub_sdk(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    smi_dir = tmp_path / "smi"
    _fake_smi(smi_dir, line, code)
    env = _environment(stub_dir, tmp_path / "home", "http://127.0.0.1:9")
    env["PATH"] = f"{smi_dir}{os.pathsep}{env['PATH']}"
    request = {**_request("doctor", out, tmp_path, {}), "depth": "quick"}
    result, _ = _call(stub_dir, "doctor", request, tmp_path, env)
    checks = result["checks"]
    assert isinstance(checks, list)
    return [item for item in checks if isinstance(item, dict)]


def _named(checks: list[dict[str, object]], name: str) -> dict[str, object]:
    found = [item for item in checks if item.get("name") == name]
    assert len(found) == 1, name
    return found[0]


@pytest.mark.parametrize(
    ("mib", "ok", "phrase"),
    [
        ("16384", False, "wan22-i2v-14b"),
        ("24576", True, "32 GB is comfortable"),
        ("32768", True, "comfortable for LTX-2.5"),
    ],
)
def test_doctor_ltx_vram_refuses_below_24_and_names_wan(
    tmp_path: Path, mib: str, ok: bool, phrase: str
) -> None:
    check = _named(_doctor_checks(tmp_path, mib), "ltx_vram")
    assert check["ok"] is ok
    assert phrase in f"{check['detail']} {check['fix']}"
    if not ok:
        assert check["fix"] and "24 GB" in str(check["detail"])


def test_doctor_ltx_vram_fails_on_an_unreadable_figure(tmp_path: Path) -> None:
    check = _named(_doctor_checks(tmp_path, "not-a-number"), "ltx_vram")
    assert check["ok"] is False
    assert "unreadable GPU VRAM 'not-a-number'" in str(check["detail"])
    assert "wan22-i2v-14b" in str(check["fix"])


def test_doctor_ltx_vram_fails_when_nvidia_smi_cannot_read(tmp_path: Path) -> None:
    check = _named(_doctor_checks(tmp_path, "", code=1), "ltx_vram")
    assert check["ok"] is False
    assert "cannot read GPU VRAM" in str(check["detail"])
    assert "wan22-i2v-14b" in str(check["fix"])


def test_doctor_names_the_ltx_cap_as_the_licence_fix(tmp_path: Path) -> None:
    licenses = _named(_doctor_checks(tmp_path, "24576"), "licenses")
    assert licenses["ok"] is True
    assert "ltx25-clip" in str(licenses["detail"])
    assert "US$10M/yr" in str(licenses["detail"])
    assert "wan22-i2v-14b" in str(licenses["detail"])


def test_an_ltx_clip_runs_verifies_and_previews_under_its_licence(tmp_path: Path) -> None:
    home, models, graph_file, stub_dir, checkout, out, url, process = _server(tmp_path)
    source = tmp_path / "primer-cuadro.png"
    PIL.Image.new("RGB", (WIDTH, HEIGHT), (12, 34, 56)).save(source)
    entry = _clip_entry(source)
    inputs = {"workflow": LTX_FLOW, "image": [entry]}
    try:
        env = _environment(stub_dir, home, url)
        request = _request("run", out, tmp_path, models, inputs=inputs, capability=CLIP_CAPABILITY)
        result, printed = _call(stub_dir, "run", request, tmp_path, env)
        assert "bosque-niebla.mp4 ok" in printed
        asset = result["assets"][0]
        assert asset["file"] == "bosque-niebla.mp4"
        assert asset["license"] == {
            "model": "ltx25-unet",
            "spdx": "LTX-2.x-Community",
            "commercial_use": False,
            "terms_url": LTX_TERMS,
        }
        _assert_links(checkout, models)
        graph = json.loads(graph_file.read_text(encoding="utf-8"))["prompt"]
        classes = {node["class_type"] for node in graph.values()}
        assert {
            "VAELoader",
            "LTXVImgToVideo",
            "LTXVEmptyLatentAudio",
            "LTXVConcatAVLatent",
            "LTXVSeparateAVLatent",
            "LTXVAudioVAEDecode",
            "CreateVideo",
            "SaveVideo",
        } <= classes
        assert "LTXVAudioVAELoader" not in classes
        assert graph["sampler"]["inputs"]["latent_image"] == ["av_latent", 0]
        assert graph["decode"]["inputs"]["samples"] == ["separate", 0]
        assert graph["decode_audio"]["inputs"]["samples"] == ["separate", 1]
        unets = {
            node["inputs"]["unet_name"]
            for node in graph.values()
            if node["class_type"] == "UNETLoader"
        }
        assert unets == {LTX_UNET}
        video = out / "bosque-niebla.mp4"
        assert video.read_bytes() == CLIP_FIXTURE.read_bytes()
        verify_request = _request(
            "verify", out, tmp_path, models, (video,), inputs=inputs, capability=CLIP_CAPABILITY
        )
        verdict, _ = _call(stub_dir, "verify", verify_request, tmp_path, env)
        verified = verdict["assets"][0]
        assert verified["passed"] is True
        assert verified["verifier"] == "ffmpeg"
        assert verified["metrics"]["fps"] == VIDEO_FPS
        assert verified["metrics"]["width"] == WIDTH
        assert verified["metrics"]["height"] == HEIGHT
        preview_request = _request(
            "preview", out, tmp_path, models, (video,), inputs=inputs, capability=CLIP_CAPABILITY
        )
        _call(stub_dir, "preview", preview_request, tmp_path, env)
        preview = json.loads((out / "bosque-niebla.mp4.preview.json").read_text(encoding="utf-8"))
        assert preview["kind"] == "video"
        assert preview["fps"] == VIDEO_FPS
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_omitting_workflow_keeps_wan22_default_under_apache(tmp_path: Path) -> None:
    home, models, graph_file, stub_dir, _checkout, out, url, process = _server(tmp_path)
    source = tmp_path / "primer-cuadro.png"
    PIL.Image.new("RGB", (WIDTH, HEIGHT), (12, 34, 56)).save(source)
    inputs = {"image": [_clip_entry(source)]}
    try:
        env = _stage_environment(stub_dir, home, url, graph_file, tmp_path)
        request = _request("run", out, tmp_path, models, inputs=inputs, capability=CLIP_CAPABILITY)
        result, _ = _call(stub_dir, "run", request, tmp_path, env)
        assert result["assets"][0]["license"] == {
            "model": "wan14b-high-unet",
            "spdx": "Apache-2.0",
            "commercial_use": True,
        }
        first, second = _stage_graphs(graph_file)
        classes = {node["class_type"] for node in (*first.values(), *second.values())}
        assert "WanImageToVideo" in classes
        assert not any(name.startswith("LTXV") for name in classes)
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_a_mixed_custom_flow_records_the_capped_ltx_license(tmp_path: Path) -> None:
    home, models, _graph_file, stub_dir, _checkout, out, url, process = _server(tmp_path)
    source = tmp_path / "primer-cuadro.png"
    PIL.Image.new("RGB", (WIDTH, HEIGHT), (12, 34, 56)).save(source)
    wan_flow = json.loads(
        (
            Path(__file__).resolve().parents[1]
            / "packages"
            / "comfy-xl"
            / "flows"
            / "wan22-i2v-14b.json"
        ).read_text(encoding="utf-8")
    )
    wan_flow["graph"]["clip"]["inputs"]["clip_name"] = (
        "gemma4-12b-with-proj-ltx-2.5-bf16.safetensors"
    )
    custom = tmp_path / "mixed.json"
    custom.write_text(json.dumps(wan_flow), encoding="utf-8")
    inputs = {"flow": custom.name, "image": [_clip_entry(source)]}
    try:
        env = _environment(stub_dir, home, url)
        request = _request("run", out, tmp_path, models, inputs=inputs, capability=CLIP_CAPABILITY)
        result, _ = _call(stub_dir, "run", request, tmp_path, env)
        assert result["assets"][0]["license"] == {
            "model": "ltx25-clip",
            "spdx": "LTX-2.x-Community",
            "commercial_use": False,
            "terms_url": LTX_TERMS,
        }
    finally:
        process.terminate()
        process.wait(timeout=10)
