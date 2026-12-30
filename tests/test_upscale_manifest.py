"""The upscale manifest, its index entry, README row, and uv lockfile."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "upscale"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
README = (ROOT / "README.md").read_text(encoding="utf-8")

EXPECTED_RAM_GB = 4
EXPECTED_MODELS = ("seedvr2", "span-x4", "realplksr-x4", "hat-x4")
EXPECTED_DISK_GB = 6
EXPECTED_SERVER_REV = "2f8943324e1eae89a5ee6c7db93602299246b5f1"
EXPECTED_UNET_SHA256 = "240e75e0c17cf2845d559b25254a230ff7458f81449d7a8c5e7e3fb8275c7b3c"
EXPECTED_UNET_BYTES = 5163295248
EXPECTED_VAE_SHA256 = "b5bb0339acb5b52545911ea29a51b4c5b805776a779222b5a14591571f42e21c"
EXPECTED_VAE_BYTES = 127759464
EXPECTED_SEEDVR2_UNET_SHA256 = "c3dec8bcc5916843a8a858572970597462e1f2dc598d6dfd818f6cd40f53a157"
EXPECTED_SEEDVR2_UNET_BYTES = 3458259704
EXPECTED_SEEDVR2_VAE_SHA256 = "20678548f420d98d26f11442d3528f8b8c94e57ee046ef93dbb7633da8612ca1"
EXPECTED_SEEDVR2_VAE_BYTES = 501324814
ES_SUMMARY_MAX = 200
TILE_SIZE = 1024
TILE_OVERLAP = 128
TILE_TEMPORAL_SIZE = 64
TILE_TEMPORAL_OVERLAP = 8


def test_upscale_is_registered_in_index_and_readme() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "upscale" in names
    assert "| image | upscale |" in README


def test_package_metadata_and_requirements() -> None:
    assert MANIFEST["name"] == "upscale"
    assert MANIFEST["version"] == "0.4.0"
    assert MANIFEST["requires_facet"] == ">=0.1.0b2,<0.2"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["facet"] == "image"
    assert MANIFEST["uses"] == ["comfyclient"]
    assert MANIFEST["provider"] == "ByteDance-Seed SeedVR2 via ComfyUI"
    assert MANIFEST["tool_name"] == "SeedVR2"
    server = MANIFEST["engine"]["server"]
    assert server["repo"] == "https://github.com/comfyanonymous/ComfyUI.git"
    assert server["rev"] == EXPECTED_SERVER_REV
    assert server["launch"][:2] == ["python", "main.py"]
    assert server["health_url"] == "http://127.0.0.1:{{port}}/system_stats"
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert MANIFEST["requirements"] == {
        "gpu": True,
        "gpu_vendors": ["nvidia", "amd"],
        "vram_gb": 8,
        "ram_gb": EXPECTED_RAM_GB,
        "disk_gb": EXPECTED_DISK_GB,
        "exclusive": True,
        "platforms": ["linux"],
    }


def test_amd_server_lock_matches_comfy() -> None:
    """AMD runs the same ROCm 7.2 lock layout as the comfy packages."""
    amd = MANIFEST["engine"]["server"]["amd"]
    assert amd["lock"] == "rocm.lock"
    assert amd["index_url"] == "https://download.pytorch.org/whl/rocm7.2"
    assert (PACKAGE / "rocm.lock").is_file()


def test_server_launch_without_cpu_declares_gpu() -> None:
    """A ComfyUI server without --cpu dies on a host with no GPU, so it must declare gpu = true."""
    violators: list[str] = []
    for package in sorted((ROOT / "packages").iterdir()):
        manifest = package / "package.toml"
        if not manifest.is_file():
            continue
        parsed = tomllib.loads(manifest.read_text(encoding="utf-8"))
        server = parsed.get("engine", {}).get("server")
        if not server or "main.py" not in server.get("launch", []):
            continue
        if "--cpu" in server["launch"]:
            continue
        if parsed.get("requirements", {}).get("gpu") is not True:
            violators.append(package.name)
    assert violators == [], f"server launch lacks --cpu but gpu is not true: {violators}"


def test_licenses_and_pinned_models() -> None:
    licenses = [(item["subject"], item["spdx"]) for item in MANIFEST["licenses"]]
    assert licenses == [
        ("SeedVR2", "Apache-2.0"),
        ("pillow", "MIT-CMU"),
        ("spandrel", "MIT"),
        ("ComfyUI", "GPL-3.0-or-later"),
        ("imageio-ffmpeg", "BSD-2-Clause"),
        ("RelayVSR", "Apache-2.0"),
    ]
    models = {model["id"]: model for model in MANIFEST["models"]}
    assert set(models) == {
        "upscale-seedvr2-unet",
        "upscale-seedvr2-vae",
        "relayvsr-x2-unet",
        "relayvsr-x2-vae",
    }
    unet = models["upscale-seedvr2-unet"]
    assert unet["url"].endswith("diffusion_models/seedvr2_3b_int8_convrot.safetensors")
    assert unet["sha256"] == EXPECTED_SEEDVR2_UNET_SHA256
    assert unet["bytes"] == EXPECTED_SEEDVR2_UNET_BYTES
    assert unet["spdx"] == "Apache-2.0"
    assert unet["commercial_use"] is True
    assert unet["requires_acceptance"] is False
    vae = models["upscale-seedvr2-vae"]
    assert vae["url"].endswith("vae/seedvr2_ema_vae_fp16.safetensors")
    assert vae["sha256"] == EXPECTED_SEEDVR2_VAE_SHA256
    assert vae["bytes"] == EXPECTED_SEEDVR2_VAE_BYTES
    assert vae["spdx"] == "Apache-2.0"
    assert vae["commercial_use"] is True
    assert vae["requires_acceptance"] is False
    relay_unet = models["relayvsr-x2-unet"]
    assert relay_unet["sha256"] == EXPECTED_UNET_SHA256
    assert relay_unet["bytes"] == EXPECTED_UNET_BYTES
    assert relay_unet["spdx"] == "Apache-2.0"
    assert relay_unet["commercial_use"] is True
    assert relay_unet["requires_acceptance"] is False
    relay_vae = models["relayvsr-x2-vae"]
    assert relay_vae["sha256"] == EXPECTED_VAE_SHA256
    assert relay_vae["bytes"] == EXPECTED_VAE_BYTES
    assert relay_vae["spdx"] == "Apache-2.0"
    assert relay_vae["commercial_use"] is True
    assert relay_vae["requires_acceptance"] is False


def test_seedvr2_models_match_comfy_xl() -> None:
    """The seedvr2 rows copy url, hash, bytes and licence from comfy-xl."""
    other = tomllib.loads((ROOT / "packages" / "comfy-xl" / "package.toml").read_text())
    by_id = {model["id"]: model for model in other["models"]}
    mine = {model["id"]: model for model in MANIFEST["models"]}
    pairs = (
        ("upscale-seedvr2-unet", "seedvr2-unet"),
        ("upscale-seedvr2-vae", "seedvr2-vae"),
    )
    for model_id, xl_id in pairs:
        for key in ("url", "sha256", "bytes", "path", "spdx", "commercial_use"):
            assert mine[model_id][key] == by_id[xl_id][key], (model_id, key)


def test_pyproject_and_uv_lock() -> None:
    pyproject = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == MANIFEST["version"]
    assert pyproject["project"]["dependencies"] == [
        "pillow==13.0.0",
        "torch==2.13.0",
        "spandrel",
        "imageio-ffmpeg==0.6.0",
    ]
    assert pyproject["tool"]["uv"]["package"] is False
    assert (PACKAGE / "uv.lock").is_file()


def test_enhance_capability_schema() -> None:
    cap = MANIFEST["capabilities"]["enhance"]
    assert cap["kind"] == "image"
    assert cap["preview"] == {"viewer": "image"}
    assert "SeedVR2" in cap["summary"]
    assert "3072" in cap["summary"]
    assert "SeedVR2" in cap["i18n"]["es"]["summary"]
    assert "3072" in cap["i18n"]["es"]["summary"]
    assert "Real-ESRGAN" not in cap["summary"]
    inputs = cap["inputs"]
    assert set(inputs) == {"image", "name", "scale", "model", "format"}
    assert inputs["image"]["type"] == "path" and inputs["image"]["required"] is True
    assert inputs["name"]["type"] == "string" and inputs["name"]["required"] is True
    assert inputs["name"]["pattern"] == "^[a-z0-9][a-z0-9-]*$"
    assert inputs["scale"]["values"] == ["2", "4"]
    assert inputs["scale"]["default"] == "4"
    assert inputs["model"]["values"] == list(EXPECTED_MODELS)
    assert inputs["model"]["default"] == "seedvr2"
    assert "realesrgan" not in " ".join(inputs["model"]["values"])
    assert inputs["format"]["values"] == ["png", "jpg", "webp"]
    assert inputs["format"]["default"] == "png"


def test_video_capability_schema() -> None:
    cap = MANIFEST["capabilities"]["video"]
    assert cap["kind"] == "video"
    assert cap["preview"] == {"viewer": "video"}
    assert cap["summary"]
    assert len(cap["i18n"]["es"]["summary"]) <= ES_SUMMARY_MAX
    inputs = cap["inputs"]
    assert set(inputs) == {"video", "name", "seed", "detail"}
    assert inputs["video"]["type"] == "path" and inputs["video"]["required"] is True
    assert inputs["name"]["type"] == "string" and inputs["name"]["required"] is True
    assert inputs["name"]["pattern"] == "^[a-z0-9][a-z0-9-]*$"
    assert inputs["seed"]["type"] == "integer"
    assert inputs["seed"]["default"] == 0
    assert inputs["detail"]["type"] == "number"
    assert inputs["detail"]["default"] == 1.0
    assert inputs["detail"]["min"] == 0
    assert inputs["detail"]["max"] == 1


def test_seedvr_flow_uses_tiled_vae_and_lab() -> None:
    """The enhance flow encodes and decodes in fixed tiles with lab correction."""
    flow = json.loads((PACKAGE / "flows" / "seedvr2-image.json").read_text(encoding="utf-8"))
    assert flow["uploads"] == ["image"]
    graph = flow["graph"]
    by_class = {}
    for body in graph.values():
        by_class.setdefault(body.get("class_type"), []).append(body)
    assert "VAEEncode" not in by_class
    assert "VAEDecode" not in by_class
    for key in ("VAEEncodeTiled", "VAEDecodeTiled"):
        (node,) = by_class[key]
        assert node["inputs"]["tile_size"] == TILE_SIZE
        assert node["inputs"]["overlap"] == TILE_OVERLAP
        assert node["inputs"]["temporal_size"] == TILE_TEMPORAL_SIZE
        assert node["inputs"]["temporal_overlap"] == TILE_TEMPORAL_OVERLAP
    (post,) = by_class["SeedVR2PostProcessing"]
    assert post["inputs"]["color_correction_method"] == "lab"
    (unet,) = by_class["UNETLoader"]
    assert unet["inputs"]["unet_name"] == "seedvr2_3b_int8_convrot.safetensors"
    (vae,) = by_class["VAELoader"]
    assert vae["inputs"]["vae_name"] == "seedvr2_ema_vae_fp16.safetensors"


def test_relayvsr_flow_is_single_step() -> None:
    flow = json.loads((PACKAGE / "flows" / "relayvsr-x2.json").read_text(encoding="utf-8"))
    assert flow["uploads"] == ["image"]
    assert flow["params"]["steps"] == 1
    assert flow["params"]["cfg"] == 1
    assert flow["params"]["sampler"] == "euler"
    assert flow["params"]["scheduler"] == "simple"
    assert flow["params"]["detail"] == 1.0
    graph = flow["graph"]
    assert "CLIPLoader" not in {body.get("class_type") for body in graph.values()}
    sampler = next(body for body in graph.values() if body.get("class_type") == "KSampler")
    assert sampler["inputs"]["steps"] == 1
    assert sampler["inputs"]["cfg"] == 1
    assert sampler["inputs"]["denoise"] == 1


def test_no_realesrgan_string_or_file_remains() -> None:
    """Neither the Real-ESRGAN values nor their files survive the switch."""
    hits: list[str] = []
    for path in sorted(PACKAGE.rglob("*")):
        if path.is_dir() or "__pycache__" in path.parts:
            continue
        if "realesrgan" in path.name.lower():
            hits.append(str(path))
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        lowered = text.lower()
        if "realesrgan" in lowered or "ncnn" in lowered or "vulkan" in lowered:
            hits.append(str(path))
    assert hits == []
    assert {path.name for path in (PACKAGE / "flows").iterdir()} == {
        "relayvsr-x2.json",
        "seedvr2-image.json",
    }
