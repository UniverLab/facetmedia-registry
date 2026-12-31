"""The acestep manifest: the server pin, the backend-owned models and the bed.

The registry suite runs without the core, so these checks read the manifest as
data: the ``[engine.server]`` a facet starts, the two checkpoints the server
fetches, and the closed set of inputs facet validates a piece against. The
approved allegro piece is the regression test that the input names and the
``duration`` bound are real.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "acestep"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
COMFY = tomllib.loads((ROOT / "packages" / "comfy" / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
BED = MANIFEST["capabilities"]["bed"]
INPUTS = BED["inputs"]
EXAMPLE = PACKAGE / "examples" / "baroque-allegro.toml"

#: The requirements and the cap the manifest declares.
RAM_GB = 16
DISK_GB = 24
MAX_DURATION = 30
MIN_TARGET_DURATION = 30
MAX_TARGET_DURATION = 300
DURATION_TOLERANCE_S = 1.0
PEAK_DBFS_MIN = -40.0
VRAM_GB = 8
#: The pinned byte counts of the four facet-owned checkpoints.
TURBO_BYTES = 4787825604
SMALL_CLIP_BYTES = 1191588248
BIG_CLIP_BYTES = 3708523360
VAE_BYTES = 337431732
#: A full git revision, forty lowercase hex digits.
REV_RE = re.compile(r"[0-9a-f]{40}\Z")
#: The bed defaults the runner sends when a piece leaves them unset.
DEFAULT_SEED = 0
DEFAULT_STEPS = 8
DEFAULT_GUIDANCE = 7.0
#: The tempo bounds a bed accepts.
MIN_BPM = 30
MAX_BPM = 300


def test_index_lists_the_acestep_package() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "acestep" in names


def test_the_package_is_the_audio_facet_with_one_bed() -> None:
    assert MANIFEST["name"] == "acestep"
    assert MANIFEST["facet"] == "audio"
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert MANIFEST["uses"] == ["audiopreview", "comfyclient"]
    assert sorted(MANIFEST["capabilities"]) == ["bed"]
    assert BED["kind"] == "audio"
    assert BED["preview"]["viewer"] == "audio"


def test_the_server_is_the_pinned_comfyui_launched_on_the_free_port() -> None:
    engine = MANIFEST["engine"]
    assert engine["type"] == "python-env"
    assert engine["python"] == "3.12"
    server = engine["server"]
    assert server["repo"] == "https://github.com/comfyanonymous/ComfyUI.git"
    assert server["rev"] == COMFY["engine"]["server"]["rev"]
    assert REV_RE.fullmatch(server["rev"])
    assert server["requirements"] == "requirements.txt"
    assert server["launch"][:2] == ["python", "main.py"]
    assert "--disable-pinned-memory" in server["launch"]
    assert any("{{port}}" in token for token in server["launch"])
    assert server["health_url"] == "http://127.0.0.1:{{port}}/system_stats"
    assert "timeout_s" not in server
    amd = engine["server"]["amd"]
    assert amd == {"lock": "rocm.lock", "index_url": "https://download.pytorch.org/whl/rocm7.2"}
    assert (PACKAGE / "rocm.lock").is_file()


def test_the_requirements_are_one_gpu_job() -> None:
    requirements = MANIFEST["requirements"]
    assert requirements["gpu"] is True
    assert requirements["gpu_vendors"] == ["nvidia", "amd"]
    assert requirements["vram_gb"] == VRAM_GB
    assert requirements["ram_gb"] == RAM_GB
    assert requirements["disk_gb"] == DISK_GB
    assert requirements["exclusive"] is True
    assert requirements["platforms"] == ["linux"]


def test_the_package_version_is_the_comfy_engine_release() -> None:
    parts = tuple(int(piece) for piece in str(MANIFEST["version"]).split("."))
    assert parts == (0, 4, 0)


def test_the_four_models_are_facet_owned_and_mit() -> None:
    models = {model["id"]: model for model in MANIFEST["models"]}
    assert set(models) == {
        "acestep-turbo-unet",
        "acestep-qwen-06b-clip",
        "acestep-qwen-17b-clip",
        "acestep-vae",
    }
    for model in models.values():
        assert model["spdx"] == "MIT"
        assert model["commercial_use"] is True
        assert model["requires_acceptance"] is False
        assert "backend" not in model
    turbo = models["acestep-turbo-unet"]
    assert turbo["url"] == (
        "https://huggingface.co/Comfy-Org/ACE-Step-1.5/resolve/"
        "371bb1680f8c88d8c1083f6ffb6330d3d55bff76/split_files/diffusion_models/"
        "acestep_v1.5_turbo.safetensors"
    )
    assert turbo["sha256"] == "3f6e0797fad420a39bd33979eb6e840e30989e34a3794e843d23b60ec6e422d7"
    assert turbo["bytes"] == TURBO_BYTES
    assert turbo["path"] == "acestep-turbo-unet/acestep_v1.5_turbo.safetensors"
    small = models["acestep-qwen-06b-clip"]
    assert small["url"] == (
        "https://huggingface.co/Comfy-Org/ACE-Step-1.5/resolve/"
        "371bb1680f8c88d8c1083f6ffb6330d3d55bff76/split_files/text_encoders/"
        "qwen_0.6b_ace15.safetensors"
    )
    assert small["sha256"] == "fd4590c82153b8ddb67e15a2e7aaa8afa8b83a858c8a9b82a4831063156aa7a7"
    assert small["bytes"] == SMALL_CLIP_BYTES
    assert small["path"] == "acestep-qwen-06b-clip/qwen_0.6b_ace15.safetensors"
    big = models["acestep-qwen-17b-clip"]
    assert big["url"] == (
        "https://huggingface.co/Comfy-Org/ACE-Step-1.5/resolve/"
        "371bb1680f8c88d8c1083f6ffb6330d3d55bff76/split_files/text_encoders/"
        "qwen_1.7b_ace15.safetensors"
    )
    assert big["sha256"] == "ed63e9247d1f55f3ace04fa11e95b085fc82d459c82c5626f0b2e37b91ebd710"
    assert big["bytes"] == BIG_CLIP_BYTES
    assert big["path"] == "acestep-qwen-17b-clip/qwen_1.7b_ace15.safetensors"
    vae = models["acestep-vae"]
    assert vae["url"] == (
        "https://huggingface.co/Comfy-Org/ACE-Step-1.5/resolve/"
        "371bb1680f8c88d8c1083f6ffb6330d3d55bff76/split_files/vae/"
        "ace_1.5_vae.safetensors"
    )
    assert vae["sha256"] == "6de92e3a862acd287e08b024ac90f0783a8635451b728721a33ff03565bcb2bb"
    assert vae["bytes"] == VAE_BYTES
    assert vae["path"] == "acestep-vae/ace_1.5_vae.safetensors"


def test_the_bed_inputs_are_caption_name_and_duration() -> None:
    assert set(INPUTS) == {
        "caption",
        "name",
        "duration",
        "target-duration",
        "seed",
        "steps",
        "guidance",
        "bpm",
        "key",
        "time-signature",
        "tier",
    }
    assert INPUTS["caption"]["type"] == "string"
    assert INPUTS["caption"]["required"] is True
    assert INPUTS["name"]["type"] == "string"
    assert INPUTS["name"]["required"] is True
    assert INPUTS["name"]["pattern"] == "^[a-z0-9][a-z0-9-]*$"
    assert INPUTS["duration"]["type"] == "number"
    assert INPUTS["duration"]["required"] is True
    assert INPUTS["duration"]["max"] == MAX_DURATION
    assert INPUTS["target-duration"]["type"] == "number"
    assert INPUTS["target-duration"]["required"] is False
    assert INPUTS["target-duration"]["min"] == MIN_TARGET_DURATION
    assert INPUTS["target-duration"]["max"] == MAX_TARGET_DURATION
    assert "default" not in INPUTS["target-duration"]
    target_desc = INPUTS["target-duration"]["description"]
    assert "30" in target_desc and "300" in target_desc
    assert "1.2 s" in target_desc and "-50 dB" in target_desc
    assert INPUTS["seed"]["type"] == "integer"
    assert INPUTS["seed"]["default"] == DEFAULT_SEED
    assert INPUTS["seed"]["min"] == DEFAULT_SEED
    assert INPUTS["steps"]["type"] == "integer"
    assert INPUTS["steps"]["default"] == DEFAULT_STEPS
    assert INPUTS["steps"]["min"] == 1
    assert INPUTS["guidance"]["type"] == "number"
    assert INPUTS["guidance"]["default"] == DEFAULT_GUIDANCE
    assert INPUTS["guidance"]["min"] == 0
    assert INPUTS["bpm"]["type"] == "integer"
    assert INPUTS["bpm"]["required"] is False
    assert INPUTS["bpm"]["min"] == MIN_BPM
    assert INPUTS["bpm"]["max"] == MAX_BPM
    assert "default" not in INPUTS["bpm"]
    assert INPUTS["key"]["type"] == "string"
    assert INPUTS["key"]["required"] is False
    assert "default" not in INPUTS["key"]
    assert INPUTS["time-signature"]["type"] == "enum"
    assert INPUTS["time-signature"]["values"] == ["2/4", "3/4", "4/4", "6/8"]
    assert INPUTS["time-signature"]["required"] is False
    assert "default" not in INPUTS["time-signature"]
    assert INPUTS["tier"]["type"] == "enum"
    assert INPUTS["tier"]["values"] == ["2b", "xl"]
    assert INPUTS["tier"]["required"] is False
    assert INPUTS["tier"]["default"] == "2b"


def test_the_bed_verifies_duration_and_peak() -> None:
    assert BED["verify"]["thresholds"] == {
        "duration_tolerance_s": DURATION_TOLERANCE_S,
        "peak_dbfs_min": PEAK_DBFS_MIN,
    }


def test_the_example_piece_is_runnable() -> None:
    data = tomllib.loads(EXAMPLE.read_text(encoding="utf-8"))
    inputs = data["inputs"]
    assert set(inputs) <= set(INPUTS)
    assert set(inputs) == {"caption", "name", "duration"}
    assert re.fullmatch(INPUTS["name"]["pattern"], inputs["name"])
    assert inputs["duration"] == MAX_DURATION
    assert "No drums, no percussion, no bass beat, no synthesizers" in inputs["caption"]


def test_the_xl_example_names_the_xl_tier() -> None:
    data = tomllib.loads((PACKAGE / "examples" / "xl-bed.toml").read_text(encoding="utf-8"))
    inputs = data["inputs"]
    assert set(inputs) <= set(INPUTS)
    assert inputs["tier"] == "xl"
    assert inputs["name"] == "xl-bed"
    assert re.fullmatch(INPUTS["name"]["pattern"], inputs["name"])
    assert inputs["duration"] == MAX_DURATION
    assert "No drums, no percussion, no bass beat, no synthesizers" in inputs["caption"]
