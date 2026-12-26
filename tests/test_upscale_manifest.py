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

EXPECTED_MODEL_ID = "realesrgan-ncnn-vulkan-20220424-ubuntu"
EXPECTED_MODEL_SHA256 = "e5aa6eb131234b87c0c51f82b89390f5e3e642b7b70f2b9bbe95b6a285a40c96"
EXPECTED_MODEL_BYTES = 46931474
EXPECTED_RAM_GB = 4
EXPECTED_MODELS = (
    "realesrgan-x4plus",
    "realesrgan-x4plus-anime",
    "realesr-animevideov3",
    "span-x4",
    "realplksr-x4",
    "hat-x4",
)
EXPECTED_DISK_GB = 6
EXPECTED_SERVER_REV = "2f8943324e1eae89a5ee6c7db93602299246b5f1"
EXPECTED_UNET_SHA256 = "240e75e0c17cf2845d559b25254a230ff7458f81449d7a8c5e7e3fb8275c7b3c"
EXPECTED_UNET_BYTES = 5163295248
EXPECTED_VAE_SHA256 = "b5bb0339acb5b52545911ea29a51b4c5b805776a779222b5a14591571f42e21c"
EXPECTED_VAE_BYTES = 127759464
ES_SUMMARY_MAX = 200


def test_upscale_is_registered_in_index_and_readme() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "upscale" in names
    assert "| image | upscale |" in README


def test_package_metadata_and_requirements() -> None:
    assert MANIFEST["name"] == "upscale"
    assert MANIFEST["version"] == "0.3.2"
    assert MANIFEST["requires_facet"] == ">=0.1.0b2,<0.2"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["facet"] == "image"
    assert MANIFEST["uses"] == ["comfyclient"]
    assert MANIFEST["provider"] == "Xintao Wang · Real-ESRGAN ncnn Vulkan"
    assert MANIFEST["tool_name"] == "Real-ESRGAN"
    server = MANIFEST["engine"]["server"]
    assert server["repo"] == "https://github.com/comfyanonymous/ComfyUI.git"
    assert server["rev"] == EXPECTED_SERVER_REV
    assert server["launch"][:2] == ["python", "main.py"]
    assert server["health_url"] == "http://127.0.0.1:{{port}}/system_stats"
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert MANIFEST["requirements"] == {
        "gpu": True,
        "ram_gb": EXPECTED_RAM_GB,
        "disk_gb": EXPECTED_DISK_GB,
        "exclusive": True,
        "platforms": ["linux"],
    }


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


def test_licenses_and_pinned_model() -> None:
    licenses = [(item["subject"], item["spdx"]) for item in MANIFEST["licenses"]]
    assert licenses == [
        ("realesrgan-ncnn-vulkan", "MIT"),
        ("Real-ESRGAN weights", "BSD-3-Clause"),
        ("pillow", "MIT-CMU"),
        ("spandrel", "MIT"),
        ("ComfyUI", "GPL-3.0-or-later"),
        ("imageio-ffmpeg", "BSD-2-Clause"),
        ("RelayVSR", "Apache-2.0"),
    ]
    models = {model["id"]: model for model in MANIFEST["models"]}
    assert set(models) == {
        EXPECTED_MODEL_ID,
        "relayvsr-x2-unet",
        "relayvsr-x2-vae",
    }
    model = models[EXPECTED_MODEL_ID]
    assert model["sha256"] == EXPECTED_MODEL_SHA256
    assert model["bytes"] == EXPECTED_MODEL_BYTES
    assert (
        model["path"]
        == "realesrgan-ncnn-vulkan-20220424-ubuntu/realesrgan-ncnn-vulkan-20220424-ubuntu.zip"
    )
    assert model["spdx"] == "BSD-3-Clause"
    assert model["commercial_use"] is True
    assert model["requires_acceptance"] is False
    unet = models["relayvsr-x2-unet"]
    assert unet["sha256"] == EXPECTED_UNET_SHA256
    assert unet["bytes"] == EXPECTED_UNET_BYTES
    assert unet["spdx"] == "Apache-2.0"
    assert unet["commercial_use"] is True
    assert unet["requires_acceptance"] is False
    vae = models["relayvsr-x2-vae"]
    assert vae["sha256"] == EXPECTED_VAE_SHA256
    assert vae["bytes"] == EXPECTED_VAE_BYTES
    assert vae["spdx"] == "Apache-2.0"
    assert vae["commercial_use"] is True
    assert vae["requires_acceptance"] is False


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
    assert cap["summary"]
    assert cap["i18n"]["es"]["summary"]
    inputs = cap["inputs"]
    assert set(inputs) == {"image", "name", "scale", "model", "format"}
    assert inputs["image"]["type"] == "path" and inputs["image"]["required"] is True
    assert inputs["name"]["type"] == "string" and inputs["name"]["required"] is True
    assert inputs["name"]["pattern"] == "^[a-z0-9][a-z0-9-]*$"
    assert inputs["scale"]["values"] == ["2", "4"]
    assert inputs["scale"]["default"] == "4"
    assert inputs["model"]["values"] == list(EXPECTED_MODELS)
    assert inputs["model"]["default"] == "realesrgan-x4plus"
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
