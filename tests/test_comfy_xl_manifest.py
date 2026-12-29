"""The comfy-xl manifest: the server pin, the twelve models and the prompt guard.

The registry suite runs without the core, so the checks here read the
manifest and the flows as data. The closed item set pins what the core turns
into ``invalid_input``: each capability's items are pinned exactly, so a
piece that adds a key the manifest does not declare is rejected before
anything runs. The guard is the manifest's own ``pattern``, applied the way
``facetmedia.schema`` applies it (``re.fullmatch``).
"""

from __future__ import annotations

import importlib.util
import json
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
from facet_registry import facet_capability
from facetmedia.schema import validate

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "comfy-xl"
COMFY = ROOT / "packages" / "comfy"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
COMFY_MANIFEST = tomllib.loads((COMFY / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
FLOW = json.loads((PACKAGE / "flows" / "z-image.json").read_text(encoding="utf-8"))
FLOW_EDIT = json.loads((PACKAGE / "flows" / "qwen-image-edit.json").read_text(encoding="utf-8"))
FLOW_WAN = json.loads((PACKAGE / "flows" / "wan22-i2v-14b.json").read_text(encoding="utf-8"))
FLOW_RAPIDO = json.loads(
    (PACKAGE / "flows" / "wan22-i2v-14b-fast.json").read_text(encoding="utf-8")
)
FLOW_SEEDVR2 = json.loads((PACKAGE / "flows" / "seedvr2.json").read_text(encoding="utf-8"))
FLOW_SEEDVR2_VIDEO = json.loads(
    (PACKAGE / "flows" / "seedvr2-video.json").read_text(encoding="utf-8")
)
CAPABILITY = MANIFEST["capabilities"]["still"]
EDIT = MANIFEST["capabilities"]["edit"]
CLIP = MANIFEST["capabilities"]["clip"]
RESTORE = MANIFEST["capabilities"]["restore"]
RESTORE_CLIP = MANIFEST["capabilities"]["restore-clip"]
IMAGE = CAPABILITY["inputs"]["image"]
ITEMS = IMAGE["items"]
EDIT_ITEMS = EDIT["inputs"]["image"]["items"]
EDIT_SOURCE = EDIT["inputs"]["source"]
CLIP_ITEMS = CLIP["inputs"]["image"]["items"]
RESTORE_ITEMS = RESTORE["inputs"]["image"]["items"]
RESTORE_SOURCE = RESTORE["inputs"]["source"]
RESTORE_CLIP_ITEMS = RESTORE_CLIP["inputs"]["image"]["items"]
GUARD = re.compile(ITEMS["prompt"]["pattern"])

#: The requirements and image defaults the manifest declares.
VRAM_GB = 24
RAM_GB = 32
DISK_GB = 170
DEFAULT_WIDTH = 1344
DEFAULT_HEIGHT = 768
DEFAULT_CLIP_WIDTH = 1280
DEFAULT_CLIP_HEIGHT = 704
DEFAULT_CLIP_LENGTH = 49
#: The one side a piece may give: the runner derives the other from the source.
GIVEN_WIDTH = 1280
EDIT_STEPS = 40
EDIT_CFG = 4
EDIT_SHIFT = 3.1
STEPS = 25
SHIFT = 3
CFG = 4
WAN_STEPS = 20
WAN_CFG = 5
WAN_SHIFT = 8
RAPIDO_STEPS = 4
RAPIDO_CFG = 1
RAPIDO_STRENGTH = 1.0
SIDE_MIN = 64
SIDE_MAX = 2048
SIDE_MULTIPLE = 64
STEPS_MIN = 1
CFG_MIN = 0
SHIFT_MIN = 0
#: The core's skill description bounds.
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200

#: The sampling knobs an entry may set: manifest type and minimum, if any.
KNOB_FIELDS = {
    "steps": ("integer", STEPS_MIN),
    "cfg": ("number", CFG_MIN),
    "sampler": ("string", None),
    "scheduler": ("string", None),
    "shift": ("number", SHIFT_MIN),
}
#: A graph input's name to the placeholder and params key that fills it.
KNOB_INPUTS = {
    "steps": "steps",
    "cfg": "cfg",
    "sampler_name": "sampler",
    "scheduler": "scheduler",
    "shift": "shift",
}
#: Every flow's sampling knobs: the default each placeholder falls back to.
FLOW_KNOBS = {
    "z-image": {
        "steps": STEPS,
        "cfg": CFG,
        "sampler": "res_multistep",
        "scheduler": "simple",
        "shift": SHIFT,
    },
    "qwen-image-edit": {
        "steps": EDIT_STEPS,
        "cfg": EDIT_CFG,
        "sampler": "euler",
        "scheduler": "simple",
        "shift": EDIT_SHIFT,
    },
    "wan22-i2v-14b": {
        "steps": WAN_STEPS,
        "cfg": WAN_CFG,
        "sampler": "euler",
        "scheduler": "simple",
        "shift": WAN_SHIFT,
    },
    "wan22-i2v-14b-fast": {
        "steps": RAPIDO_STEPS,
        "cfg": RAPIDO_CFG,
        "sampler": "euler",
        "scheduler": "simple",
        "shift": WAN_SHIFT,
    },
    "ltx-2.5": {
        "steps": 8,
        "cfg": 1,
        "sampler": "euler",
        "scheduler": "simple",
        "shift": 3,
    },
    "seedvr2": {
        "steps": 1,
        "cfg": 1,
        "sampler": "euler",
        "scheduler": "simple",
    },
    "seedvr2-video": {
        "steps": 1,
        "cfg": 1,
        "sampler": "euler",
        "scheduler": "simple",
    },
}

#: Every whole word the guard must reject: data and lettering in an image.
GUARD_WORDS = (
    "caption",
    "captions",
    "chart",
    "graph",
    "label",
    "labels",
    "letter",
    "letters",
    "logo",
    "sign",
    "text",
    "title",
    "word",
    "words",
)

#: Two prompts in the lab's approved style: illustration, never data.
LAB_PROMPTS = (
    "Misty pine forest at dawn, soft volumetric light through the trees, muted teal and "
    "amber palette, wide establishing shot, large empty area of fog on the left side, "
    "cinematic, calm",
    "Loose watercolor painting of a colonial street in a small Andean town, colorful "
    "facades with wooden balconies, cobblestones, green mountains in the background, "
    "visible paper texture and pigment blooms",
)

#: The lab's engraved-plate clip: the motion first, then the engraving style,
#: with the custom negative that keeps invented hands and new objects out.
PLATE_PROMPT = (
    "The large spoked flywheel of the antique printing press spins clockwise continuously, "
    "making several full turns, its spokes clearly rotating; the foot treadle pumps up and "
    "down again and again; the round ink disc on top keeps turning. Constant steady "
    "mechanical motion through the whole clip. The image stays a 19th-century copperplate "
    "engraving: fine black ink hatching on flat cream paper, identical drawing style in "
    "every frame. Static camera, nothing else changes."
)
PLATE_NEGATIVE = (
    "static, still image, frozen, motionless, no movement, 3D render, CGI, photorealistic, "
    "metallic reflections, glossy metal, smooth shading, gradients, color change, "
    "oversaturated, camera movement, zoom, blur, text, subtitles, paper sheet, new objects, "
    "deformed machine, melting, morphing"
)

#: The twelve models the pull downloads, pinned by URL, sha256, size and path.
#: ``z-image-base-*`` carry a base prefix because the core rejects a model id
#: declared by two packages, and ``comfy`` already owns ``z-image-qwen-clip``
#: and ``z-image-vae`` for its own turbo files.
LAB_MODELS = {
    "z-image-unet": (
        "https://huggingface.co/Comfy-Org/Z-Image/resolve/"
        "94d47a468ec820d29a5dc09d4642539d76d49542/"
        "split_files/diffusion_models/z_image_bf16.safetensors",
        "996a67d3ff666946b1c25cbc16d1b1918b6cc0ac166309e23fe3b3d830263dee",
        12309866400,
        "z-image-unet/z_image_bf16.safetensors",
    ),
    "z-image-base-qwen-clip": (
        "https://huggingface.co/Comfy-Org/Z-Image/resolve/"
        "94d47a468ec820d29a5dc09d4642539d76d49542/"
        "split_files/text_encoders/qwen_3_4b.safetensors",
        "6c671498573ac2f7a5501502ccce8d2b08ea6ca2f661c458e708f36b36edfc5a",
        8044982048,
        "z-image-base-qwen-clip/qwen_3_4b.safetensors",
    ),
    "z-image-base-vae": (
        "https://huggingface.co/Comfy-Org/Z-Image/resolve/"
        "94d47a468ec820d29a5dc09d4642539d76d49542/split_files/vae/ae.safetensors",
        "afc8e28272cd15db3919bacdb6918ce9c1ed22e96cb12c4d5ed0fba823529e38",
        335304388,
        "z-image-base-vae/ae.safetensors",
    ),
    "wan14b-high-unet": (
        "https://huggingface.co/Comfy-Org/Wan-2.2/resolve/"
        "ee6f4a40737a995bf5818954cfce6d59443b0f04/"
        "split_files/diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
        "6122e79d55e0f235698d11d657f3b196c5273c830da00b2b013c5a048d5e6a42",
        14294742832,
        "wan14b-high-unet/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
    ),
    "wan14b-low-unet": (
        "https://huggingface.co/Comfy-Org/Wan-2.2/resolve/"
        "ee6f4a40737a995bf5818954cfce6d59443b0f04/"
        "split_files/diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
        "5471a457b6ac404202a5fbe6c11595a3d5641fc766b00f38763f72303fffc21e",
        14294742832,
        "wan14b-low-unet/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
    ),
    "wan14b-clip": (
        "https://huggingface.co/Comfy-Org/Wan-2.2/resolve/"
        "ee6f4a40737a995bf5818954cfce6d59443b0f04/"
        "split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
        "c3355d30191f1f066b26d93fba017ae9809dce6c627dda5f6a66eaa651204f68",
        6735906897,
        "wan14b-clip/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
    ),
    "wan14b-vae": (
        "https://huggingface.co/Comfy-Org/Wan-2.2/resolve/"
        "ee6f4a40737a995bf5818954cfce6d59443b0f04/split_files/vae/wan_2.1_vae.safetensors",
        "2fc39d31359a4b0a64f55876d8ff7fa8d780956ae2cb13463b0223e15148976b",
        253815318,
        "wan14b-vae/wan_2.1_vae.safetensors",
    ),
    "wan14b-lightx2v-high": (
        "https://huggingface.co/Comfy-Org/Wan-2.2/resolve/"
        "ee6f4a40737a995bf5818954cfce6d59443b0f04/"
        "split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
        "d176c808d6fc461999b68e321efcb7501b20b8c3797523ed0df14f7d1deff11e",
        1226977424,
        "wan14b-lightx2v-high/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
    ),
    "wan14b-lightx2v-low": (
        "https://huggingface.co/Comfy-Org/Wan-2.2/resolve/"
        "ee6f4a40737a995bf5818954cfce6d59443b0f04/"
        "split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
        "024f21de095bc8fad9809ded3e9e49a2e170dcf27075da8145ba7d60d8aab7f9",
        1226977424,
        "wan14b-lightx2v-low/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
    ),
    "qwen-edit-unet": (
        "https://huggingface.co/Comfy-Org/Qwen-Image-Edit/resolve/"
        "f68ace85e60b4a02a323e394253731947657b7d2/"
        "split_files/diffusion_models/qwen_image_edit_2511_fp8mixed.safetensors",
        "c9fdc158e46d3b61ef75f21ae866ca2fe808bf4a53643120d1c1e87c19280a4e",
        20533762817,
        "qwen-edit-unet/qwen_image_edit_2511_fp8mixed.safetensors",
    ),
    "qwen-edit-clip": (
        "https://huggingface.co/Comfy-Org/Qwen-Image/resolve/"
        "1f12b17be14c89b026c51a91d67c32f84bb047bc/"
        "split_files/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors",
        "cb5636d852a0ea6a9075ab1bef496c0db7aef13c02350571e388aea959c5c0b4",
        9384670680,
        "qwen-edit-clip/qwen_2.5_vl_7b_fp8_scaled.safetensors",
    ),
    "qwen-edit-vae": (
        "https://huggingface.co/Comfy-Org/Qwen-Image/resolve/"
        "1f12b17be14c89b026c51a91d67c32f84bb047bc/split_files/vae/qwen_image_vae.safetensors",
        "a70580f0213e67967ee9c95f05bb400e8fb08307e017a924bf3441223e023d1f",
        253806246,
        "qwen-edit-vae/qwen_image_vae.safetensors",
    ),
    "seedvr2-unet": (
        "https://huggingface.co/Comfy-Org/SeedVR2/resolve/"
        "a31b4bb015e3c4c5e0f518cfbe071c808e3929ce/"
        "diffusion_models/seedvr2_3b_int8_convrot.safetensors",
        "c3dec8bcc5916843a8a858572970597462e1f2dc598d6dfd818f6cd40f53a157",
        3458259704,
        "seedvr2-unet/seedvr2_3b_int8_convrot.safetensors",
    ),
    "seedvr2-vae": (
        "https://huggingface.co/Comfy-Org/SeedVR2/resolve/"
        "a31b4bb015e3c4c5e0f518cfbe071c808e3929ce/vae/seedvr2_ema_vae_fp16.safetensors",
        "20678548f420d98d26f11442d3528f8b8c94e57ee046ef93dbb7633da8612ca1",
        501324814,
        "seedvr2-vae/seedvr2_ema_vae_fp16.safetensors",
    ),
}


def test_index_lists_the_comfy_xl_package() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "comfy-xl" in names


def test_the_package_declares_the_shared_comfy_client() -> None:
    assert MANIFEST["uses"] == ["comfyclient"]
    assert (ROOT / "lib" / "comfyclient.py").is_file()


def test_the_package_is_the_image_facet_with_still_edit_clip_and_restore() -> None:
    assert MANIFEST["name"] == "comfy-xl"
    assert MANIFEST["facet"] == "image"
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert sorted(MANIFEST["capabilities"]) == [
        "clip",
        "edit",
        "restore",
        "restore-clip",
        "still",
    ]
    assert CAPABILITY["kind"] == "image"
    assert CAPABILITY["preview"]["viewer"] == "image"
    assert CLIP["kind"] == "video"
    assert CLIP["preview"]["viewer"] == "video"
    assert RESTORE["kind"] == "image"
    assert RESTORE["preview"]["viewer"] == "image"
    assert RESTORE_CLIP["kind"] == "video"
    assert RESTORE_CLIP["preview"]["viewer"] == "video"


def test_the_server_is_the_pinned_comfyui_shared_with_comfy() -> None:
    # comfy moved to ComfyUI v0.48.0 for FLUX 3; comfy-xl keeps its own pin.
    # comfy alone adds --disable-smart-memory to its WSL2 launch; comfy-xl keeps its own list.
    xl_engine = {
        **MANIFEST["engine"],
        "server": {
            k: v
            for k, v in MANIFEST["engine"]["server"].items()
            if k not in ("rev", "wsl_launch_extra")
        },
    }
    comfy_engine = {
        **COMFY_MANIFEST["engine"],
        "server": {
            k: v
            for k, v in COMFY_MANIFEST["engine"]["server"].items()
            if k not in ("rev", "wsl_launch_extra")
        },
    }
    assert xl_engine == comfy_engine
    server = MANIFEST["engine"]["server"]
    assert server["wsl_launch_extra"] == ["--reserve-vram", "2"]
    assert server["repo"] == "https://github.com/comfyanonymous/ComfyUI.git"
    assert server["rev"] == "3c1b7a17fdf239d35ce98cc777756f572d089795"
    assert server["launch"][:2] == ["python", "main.py"]
    assert "--disable-pinned-memory" in server["launch"]
    assert any("{{port}}" in token for token in server["launch"])
    assert server["health_url"] == "http://127.0.0.1:{{port}}/system_stats"


def test_the_requirements_are_one_24gb_gpu_job() -> None:
    requirements = MANIFEST["requirements"]
    assert requirements["gpu"] is True
    assert requirements["vram_gb"] == VRAM_GB
    assert requirements["ram_gb"] == RAM_GB
    assert requirements["disk_gb"] == DISK_GB
    assert "exclusive" not in requirements
    assert "platforms" not in requirements


def test_the_twelve_models_are_the_lab_files() -> None:
    models = {model["id"]: model for model in MANIFEST["models"]}
    # The LTX-2.5 rows are the non-commercial tier, checked apart below.
    assert set(models) - set(LTX25_MODELS) == set(LAB_MODELS)
    for model_id, (url, sha256, size, path) in LAB_MODELS.items():
        model = models[model_id]
        assert model["url"] == url
        assert model["sha256"] == sha256
        assert model["bytes"] == size
        assert model["path"] == path
        assert model["spdx"] == "Apache-2.0"
        assert model["commercial_use"] is True
        assert model["requires_acceptance"] is False
        # Per-file entries: an HF entry would download the whole revision.
        assert "hf_repo" not in model


def test_the_description_marks_the_unrun_hardware() -> None:
    assert MANIFEST["description"].endswith("(not yet run on a 24 GB GPU).")


def _assert_knob_fields(items: dict[str, dict[str, object]], names: tuple[str, ...]) -> None:
    """Each knob is optional, typed as declared, and defaults to the flow's value."""
    for name in names:
        field = items[name]
        kind, low = KNOB_FIELDS[name]
        assert field["type"] == kind, name
        assert field["required"] is False, name
        # The default lives in the flow's params, never in the manifest.
        assert "default" not in field, name
        assert "flow default" in field["description"], name
        if low is None:
            assert "min" not in field, name
        else:
            assert field["min"] == low, name


def test_the_image_input_is_closed_with_its_sizes_and_knobs() -> None:
    assert IMAGE["type"] == "array"
    assert IMAGE["required"] is True
    assert IMAGE["min_items"] == 1
    assert set(ITEMS) == {"name", "prompt", "seed", "width", "height", *KNOB_FIELDS}
    assert ITEMS["name"]["pattern"] == "^[a-z0-9][a-z0-9-]*$"
    assert ITEMS["seed"]["required"] is True
    assert ITEMS["seed"]["type"] == "integer"
    assert ITEMS["width"]["default"] == DEFAULT_WIDTH
    assert ITEMS["height"]["default"] == DEFAULT_HEIGHT
    for side in ("width", "height"):
        assert ITEMS[side]["min"] == SIDE_MIN
        assert ITEMS[side]["max"] == SIDE_MAX
    _assert_knob_fields(ITEMS, tuple(KNOB_FIELDS))


def test_every_size_field_is_a_multiple_of_64() -> None:
    """The core refuses a size the flows cannot honour, before anything runs."""
    for items in (ITEMS, EDIT_ITEMS, CLIP_ITEMS, RESTORE_ITEMS, RESTORE_CLIP_ITEMS):
        for side in ("width", "height"):
            field = items[side]
            assert field["type"] == "integer", side
            assert field["multiple_of"] == SIDE_MULTIPLE, side
            # The core also checks the declared bounds against the divisor.
            for bound in ("min", "max"):
                assert field[bound] % SIDE_MULTIPLE == 0, (side, bound)


def test_the_workflow_input_is_the_one_still_flow() -> None:
    workflow = CAPABILITY["inputs"]["workflow"]
    assert workflow["type"] == "enum"
    assert workflow["values"] == ["z-image"]
    assert "default" not in workflow
    assert "z-image" in workflow["description"]


def test_every_capability_takes_an_optional_flow() -> None:
    assert set(CAPABILITY["inputs"]) == {"image", "workflow", "flow"}
    for capability in (CAPABILITY, EDIT, CLIP, RESTORE, RESTORE_CLIP):
        flow = capability["inputs"]["flow"]
        assert flow["type"] == "path"
        assert flow["required"] is False
    for capability in (CAPABILITY, CLIP, RESTORE, RESTORE_CLIP):
        assert "Exclusive with workflow" in capability["inputs"]["flow"]["description"]


def test_the_edit_capability_is_an_image_from_a_reference() -> None:
    assert EDIT["kind"] == "image"
    assert EDIT["preview"]["viewer"] == "image"
    assert EDIT_SOURCE["type"] == "path"
    assert EDIT_SOURCE["required"] is True
    assert set(EDIT["inputs"]) == {"source", "image", "flow"}


def test_the_edit_entries_have_the_still_shape_and_defaults() -> None:
    assert set(EDIT_ITEMS) == {"name", "prompt", "seed", "width", "height", *KNOB_FIELDS}
    _assert_knob_fields(EDIT_ITEMS, tuple(KNOB_FIELDS))
    assert EDIT_ITEMS["prompt"]["pattern"] == ITEMS["prompt"]["pattern"]
    assert "default" not in EDIT_ITEMS["width"]
    assert "default" not in EDIT_ITEMS["height"]
    for side in ("width", "height"):
        assert EDIT_ITEMS[side]["min"] == ITEMS[side]["min"]
        assert EDIT_ITEMS[side]["max"] == ITEMS[side]["max"]
    assert EDIT["inputs"]["image"]["min_items"] == 1
    # The method is reference-guided: there is no denoise or strength knob.
    assert "workflow" not in EDIT["inputs"]
    assert "denoise" not in EDIT["inputs"]


def test_the_edit_flow_guides_the_latent_from_the_uploaded_image() -> None:
    graph = FLOW_EDIT["graph"]
    assert graph["source"]["class_type"] == "LoadImage"
    assert graph["source"]["inputs"]["image"] == "$image"
    assert graph["sized"]["class_type"] == "ImageScale"
    assert graph["sized"]["inputs"]["width"] == "$width"
    assert graph["sized"]["inputs"]["height"] == "$height"
    assert graph["positive_encode"]["class_type"] == "TextEncodeQwenImageEditPlus"
    assert graph["positive_encode"]["inputs"]["prompt"] == "$prompt"
    assert graph["positive_encode"]["inputs"]["image1"] == ["sized", 0]
    assert graph["negative_encode"]["inputs"]["prompt"] == ""
    assert graph["positive_method"]["class_type"] == "FluxKontextMultiReferenceLatentMethod"
    assert graph["positive_method"]["inputs"]["conditioning"] == ["positive_encode", 0]
    assert graph["negative_method"]["inputs"]["conditioning"] == ["negative_encode", 0]
    assert graph["latent"]["class_type"] == "VAEEncode"
    assert graph["latent"]["inputs"]["pixels"] == ["sized", 0]
    assert graph["sampler"]["inputs"]["latent_image"] == ["latent", 0]
    assert graph["sampler"]["inputs"]["positive"] == ["positive_method", 0]
    assert graph["sampler"]["inputs"]["negative"] == ["negative_method", 0]
    assert graph["sampler"]["inputs"]["denoise"] == 1
    assert graph["cfg_norm"]["class_type"] == "CFGNorm"
    assert graph["model_shift"]["class_type"] == "ModelSamplingAuraFlow"
    assert "LoraLoader" not in json.dumps(graph)
    assert FLOW_EDIT["uploads"] == ["image"]
    assert "denoise" not in FLOW_EDIT["params"]
    placeholders = set(re.findall(r'"\$([a-z_]+)"', json.dumps(graph)))
    assert placeholders == {
        "image",
        "prompt",
        "seed",
        "width",
        "height",
        "steps",
        "cfg",
        "shift",
        "sampler",
        "scheduler",
        "name",
    }


def test_the_edit_flow_loads_the_qwen_models() -> None:
    graph = FLOW_EDIT["graph"]
    assert graph["unet"]["inputs"]["unet_name"] == Path(LAB_MODELS["qwen-edit-unet"][3]).name
    assert graph["clip"]["inputs"]["clip_name"] == Path(LAB_MODELS["qwen-edit-clip"][3]).name
    assert graph["vae"]["inputs"]["vae_name"] == Path(LAB_MODELS["qwen-edit-vae"][3]).name
    assert FLOW_EDIT["params"]["steps"] == EDIT_STEPS
    assert FLOW_EDIT["params"]["cfg"] == EDIT_CFG
    assert FLOW_EDIT["params"]["shift"] == EDIT_SHIFT
    assert FLOW_EDIT["params"]["sampler"] == "euler"
    assert FLOW_EDIT["params"]["scheduler"] == "simple"


def test_the_clip_capability_is_a_video_from_a_first_frame() -> None:
    assert CLIP["kind"] == "video"
    assert CLIP["preview"]["viewer"] == "video"
    assert set(CLIP["inputs"]) == {"image", "workflow", "flow"}
    image = CLIP["inputs"]["image"]
    assert image["type"] == "array"
    assert image["required"] is True
    assert image["min_items"] == 1


def test_the_clip_entries_carry_their_own_first_frame() -> None:
    assert set(CLIP_ITEMS) == {
        "name",
        "image",
        "prompt",
        "seed",
        "width",
        "height",
        "length",
        "negative",
        *KNOB_FIELDS,
    }
    _assert_knob_fields(CLIP_ITEMS, tuple(KNOB_FIELDS))
    assert CLIP_ITEMS["name"]["pattern"] == ITEMS["name"]["pattern"]
    assert CLIP_ITEMS["image"]["type"] == "path"
    assert CLIP_ITEMS["image"]["required"] is True
    assert CLIP_ITEMS["prompt"]["pattern"] == ITEMS["prompt"]["pattern"]
    assert CLIP_ITEMS["seed"]["required"] is True
    assert CLIP_ITEMS["seed"]["type"] == "integer"
    assert "default" not in CLIP_ITEMS["width"]
    assert "default" not in CLIP_ITEMS["height"]
    assert CLIP_ITEMS["length"]["default"] == DEFAULT_CLIP_LENGTH


def test_the_clip_negative_is_an_optional_patternless_string() -> None:
    negative = CLIP_ITEMS["negative"]
    assert negative["type"] == "string"
    assert negative["required"] is False
    # A negative legitimately names text, subtitles and logos: no guard pattern.
    assert "pattern" not in negative
    assert "default" not in negative
    assert "default" in negative["description"]
    assert "fast" in negative["description"]


def test_still_and_edit_have_no_negative() -> None:
    assert "negative" not in ITEMS
    assert "negative" not in EDIT_ITEMS


def _assert_valid_clip_entry(entry: dict[str, object]) -> None:
    """The manifest's clip item schema, applied the way ``facet run`` does."""
    assert set(entry) <= set(CLIP_ITEMS)
    for key, field in CLIP_ITEMS.items():
        if field.get("required", False):
            assert key in entry, key
    assert re.fullmatch(CLIP_ITEMS["name"]["pattern"], str(entry["name"]))
    assert GUARD.fullmatch(str(entry["prompt"])) is not None
    assert isinstance(entry["seed"], int)
    for side in ("width", "height"):
        field = CLIP_ITEMS[side]
        value = entry.get(side, field.get("default"))
        if value is not None:
            assert field["min"] <= int(str(value)) <= field["max"]
    length = entry.get("length", CLIP_ITEMS["length"].get("default"))
    assert int(str(length)) % 4 == 1
    pattern = CLIP_ITEMS["negative"].get("pattern")
    if pattern is not None:
        assert re.fullmatch(pattern, str(entry.get("negative", ""))) is not None


def test_a_clip_piece_with_a_negative_validates() -> None:
    _assert_valid_clip_entry(
        {
            "name": "bosque-niebla",
            "image": "fondo-video.png",
            "prompt": PLATE_PROMPT,
            "negative": PLATE_NEGATIVE,
            "seed": 51,
            "width": 1280,
            "height": 704,
            "length": 49,
        }
    )


def test_a_negative_naming_text_and_subtitles_validates() -> None:
    assert "text, subtitles" in PLATE_NEGATIVE
    assert "pattern" not in CLIP_ITEMS["negative"]
    _assert_valid_clip_entry(
        {
            "name": "taza-vapor",
            "image": "taza.png",
            "prompt": LAB_PROMPTS[0],
            "negative": "static, blur, text, subtitles",
            "seed": 52,
        }
    )


def test_the_skill_teaches_the_24gb_card() -> None:
    text = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
    flat = " ".join(text.split())
    assert "24 GB of VRAM" in flat
    assert "have not yet been run on such a GPU by the lab" in flat
    assert "On an 8 GB card, use `comfy` instead." in flat


def test_an_edit_entry_without_a_size_reaches_the_runner(tmp_path: Path) -> None:
    """facet fills no size into an edit: the runner sizes it from the source."""
    (tmp_path / "source.png").write_bytes(b"png")
    piece = {
        "source": "source.png",
        "image": [{"name": "out", "prompt": "a quiet forest", "seed": 1}],
    }
    values = validate(facet_capability("comfy-xl.edit"), piece, tmp_path)
    assert values["image"] == [{"name": "out", "prompt": "a quiet forest", "seed": 1}]


def test_an_edit_entry_with_one_size_keeps_only_that_one(tmp_path: Path) -> None:
    """A given width validates and the height stays omitted for the runner."""
    (tmp_path / "source.png").write_bytes(b"png")
    piece = {
        "source": "source.png",
        "image": [{"name": "out", "prompt": "a quiet forest", "seed": 1, "width": GIVEN_WIDTH}],
    }
    entry = validate(facet_capability("comfy-xl.edit"), piece, tmp_path)["image"][0]
    assert entry["width"] == GIVEN_WIDTH
    assert "height" not in entry


def test_a_clip_entry_without_a_size_reaches_the_runner(tmp_path: Path) -> None:
    """facet fills no size into a clip: the runner sizes it from the frame."""
    (tmp_path / "frame.png").write_bytes(b"png")
    piece = {"image": [{"name": "clip", "image": "frame.png", "prompt": "fog drifting", "seed": 1}]}
    entry = validate(facet_capability("comfy-xl.clip"), piece, tmp_path)["image"][0]
    assert entry["image"].endswith("frame.png")
    assert "width" not in entry
    assert "height" not in entry


def test_a_still_entry_still_takes_the_fixed_frame(tmp_path: Path) -> None:
    """Text-to-image is unchanged: nothing given is a fixed 1344x768."""
    piece = {"image": [{"name": "out", "prompt": "a quiet forest", "seed": 1}]}
    entry = validate(facet_capability("comfy-xl.still"), piece, tmp_path)["image"][0]
    assert (entry["width"], entry["height"]) == (DEFAULT_WIDTH, DEFAULT_HEIGHT)


def test_the_clip_workflow_is_the_14b_enum() -> None:
    workflow = CLIP["inputs"]["workflow"]
    assert workflow["type"] == "enum"
    assert workflow["values"] == ["wan22-i2v-14b", "wan22-i2v-14b-fast", "ltx-2.5"]
    assert "default" not in workflow
    assert "wan22-i2v-14b" in workflow["description"]
    assert "draft" in workflow["description"]


@pytest.mark.parametrize("word", GUARD_WORDS)
def test_the_guard_rejects_every_data_word(word: str) -> None:
    assert GUARD.fullmatch(f"A quiet {word} in the scene") is None
    assert GUARD.fullmatch(word.upper()) is None


def test_the_guard_rejects_a_data_word_in_caps() -> None:
    assert GUARD.fullmatch("A CHART") is None


@pytest.mark.parametrize("prompt", LAB_PROMPTS)
def test_the_guard_accepts_the_lab_prompts(prompt: str) -> None:
    assert GUARD.fullmatch(prompt) is not None


def test_the_guard_keeps_texture_digits_and_longer_words() -> None:
    assert GUARD.fullmatch("subtle paper grain texture, 85mm lens") is not None
    # "photograph" holds "graph" and "design" holds "sign": whole words only.
    assert GUARD.fullmatch("a photograph of a design") is not None


def _words_the_pattern_refuses(pattern: str) -> set[str]:
    """Every whole word the pattern's alternation refuses, ``s?`` expanded."""
    group = re.search(r"\(\?:([^)]*)\)", pattern)
    assert group is not None, pattern
    words: set[str] = set()
    for token in group.group(1).split("|"):
        singular = token.removesuffix("s?")
        assert singular.isalpha(), token
        words.add(singular)
        if token.endswith("s?"):
            words.add(f"{singular}s")
    return words


def test_the_skill_lists_every_word_the_prompt_pattern_refuses() -> None:
    """The skill's list and the manifest's pattern cannot drift apart."""
    words = _words_the_pattern_refuses(ITEMS["prompt"]["pattern"])
    assert words == set(GUARD_WORDS)
    text = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
    missing = sorted(word for word in words if re.search(rf"\b{word}\b", text) is None)
    assert missing == []


def test_the_skill_says_a_refused_word_is_refused_negated_and_in_a_phrase() -> None:
    flat = " ".join((PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8").split())
    assert 'even negated ("no text")' in flat
    assert 'inside a phrase ("folded letter")' in flat


def test_the_skill_edit_example_takes_one_source_and_never_an_image_key() -> None:
    text = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```toml\n(.*?)```", text, re.DOTALL)
    examples = [tomllib.loads(block)["inputs"] for block in blocks if "source" in block]
    assert len(examples) == 1
    piece = examples[0]
    assert isinstance(piece["source"], str)
    entries = piece["image"]
    assert entries
    for entry in entries:
        assert {"name", "seed", "width", "height", "prompt"} <= set(entry)
        # An edit entry has no image key: the reference is the piece's source.
        assert "image" not in entry
    # A clip is the other way round: image per entry, as its first frame.
    flat = " ".join(text.split())
    assert "A clip is the mirror image" in flat
    assert "first frame" in flat


def test_the_flow_fills_the_names_of_the_three_models() -> None:
    graph = FLOW["graph"]
    assert graph["unet"]["inputs"]["unet_name"] == Path(LAB_MODELS["z-image-unet"][3]).name
    assert (
        graph["clip"]["inputs"]["clip_name"] == Path(LAB_MODELS["z-image-base-qwen-clip"][3]).name
    )
    assert graph["vae"]["inputs"]["vae_name"] == Path(LAB_MODELS["z-image-base-vae"][3]).name
    assert FLOW["params"] == {
        "width": 1344,
        "height": 768,
        "seed": 0,
        "steps": STEPS,
        "shift": SHIFT,
        "cfg": CFG,
        "sampler": "res_multistep",
        "scheduler": "simple",
    }
    placeholders = set(re.findall(r'"\$([a-z_]+)"', json.dumps(graph)))
    assert placeholders == {
        "prompt",
        "seed",
        "width",
        "height",
        "steps",
        "shift",
        "cfg",
        "sampler",
        "scheduler",
        "name",
    }


def test_the_wan_flow_samples_high_noise_then_low_noise() -> None:
    graph = FLOW_WAN["graph"]
    assert graph["unet_high"]["inputs"]["unet_name"] == Path(LAB_MODELS["wan14b-high-unet"][3]).name
    assert graph["unet_low"]["inputs"]["unet_name"] == Path(LAB_MODELS["wan14b-low-unet"][3]).name
    assert graph["clip"]["inputs"]["clip_name"] == Path(LAB_MODELS["wan14b-clip"][3]).name
    assert graph["vae"]["inputs"]["vae_name"] == Path(LAB_MODELS["wan14b-vae"][3]).name
    assert graph["start"]["class_type"] == "LoadImage"
    assert graph["start"]["inputs"]["image"] == "$image"
    assert graph["i2v"]["class_type"] == "WanImageToVideo"
    assert graph["i2v"]["inputs"]["positive"] == ["positive", 0]
    assert graph["i2v"]["inputs"]["negative"] == ["negative", 0]
    assert graph["i2v"]["inputs"]["start_image"] == ["start", 0]
    for name in ("sampler_high", "sampler_low"):
        assert graph[name]["inputs"]["positive"] == ["i2v", 0]
        assert graph[name]["inputs"]["negative"] == ["i2v", 1]
    assert graph["sampler_high"]["inputs"]["latent_image"] == ["i2v", 2]
    assert graph["sampler_low"]["inputs"]["latent_image"] == ["sampler_high", 0]
    assert graph["sampler_low"]["inputs"]["add_noise"] == "disable"
    assert FLOW_WAN["uploads"] == ["image"]
    assert FLOW_WAN["comfy_args"] == ["--disable-pinned-memory"]


def test_the_wan_flow_params_are_the_lab_clip() -> None:
    params = FLOW_WAN["params"]
    assert set(params) == {
        "width",
        "height",
        "length",
        "seed",
        "steps",
        "cfg",
        "shift",
        "sampler",
        "scheduler",
        "fps",
        "negative",
    }
    assert (params["width"], params["height"], params["length"]) == (
        DEFAULT_CLIP_WIDTH,
        DEFAULT_CLIP_HEIGHT,
        DEFAULT_CLIP_LENGTH,
    )
    assert (params["steps"], params["cfg"], params["shift"], params["fps"]) == (
        WAN_STEPS,
        WAN_CFG,
        WAN_SHIFT,
        24,
    )
    assert (params["sampler"], params["scheduler"]) == ("euler", "simple")
    assert params["negative"].strip()
    placeholders = set(re.findall(r'"\$([a-z_]+)"', json.dumps(FLOW_WAN["graph"])))
    assert placeholders == {
        "image",
        "prompt",
        "negative",
        "width",
        "height",
        "length",
        "seed",
        "steps",
        "cfg",
        "shift",
        "sampler",
        "scheduler",
        "fps",
        "name",
    }


def test_the_rapido_flow_adds_both_lightx2v_loras() -> None:
    graph = FLOW_RAPIDO["graph"]
    high = Path(LAB_MODELS["wan14b-lightx2v-high"][3]).name
    low = Path(LAB_MODELS["wan14b-lightx2v-low"][3]).name
    assert graph["lora_high"]["inputs"]["lora_name"] == high
    assert graph["lora_low"]["inputs"]["lora_name"] == low
    assert graph["model_high"]["inputs"]["model"] == ["lora_high", 0]
    assert graph["model_low"]["inputs"]["model"] == ["lora_low", 0]
    assert graph["i2v"]["class_type"] == "WanImageToVideo"
    assert graph["sampler_high"]["inputs"]["latent_image"] == ["i2v", 2]
    assert graph["sampler_low"]["inputs"]["latent_image"] == ["sampler_high", 0]
    assert graph["sampler_high"]["inputs"]["steps"] == "$steps"
    assert graph["sampler_low"]["inputs"]["cfg"] == "$cfg"
    assert FLOW_RAPIDO["params"]["steps"] == RAPIDO_STEPS
    assert FLOW_RAPIDO["params"]["cfg"] == RAPIDO_CFG
    assert FLOW_RAPIDO["params"]["lora_strength"] == RAPIDO_STRENGTH
    placeholders = set(re.findall(r'"\$([a-z_]+)"', json.dumps(graph)))
    assert "lora_strength" in placeholders


def _knob_inputs(graph: dict[str, Any]) -> dict[str, list[object]]:
    """Every sampler knob the graph carries, by the input's name."""
    found: dict[str, list[object]] = {}
    for body in graph.values():
        inputs = body.get("inputs", {})
        for key in KNOB_INPUTS:
            if key in inputs:
                found.setdefault(key, []).append(inputs[key])
    return found


def test_every_flow_has_each_knob_as_a_placeholder_with_todays_default() -> None:
    for flow_name, knobs in FLOW_KNOBS.items():
        data = json.loads((PACKAGE / "flows" / f"{flow_name}.json").read_text(encoding="utf-8"))
        for knob, default in knobs.items():
            assert data["params"][knob] == default, (flow_name, knob)
        found = _knob_inputs(data["graph"])
        assert {"steps", "cfg", "sampler_name"} <= set(found), flow_name
        for input_key, values in found.items():
            knob = KNOB_INPUTS[input_key]
            assert knob in knobs, (flow_name, input_key)
            # Every carrier is a placeholder, never a literal left in the flow.
            assert values == [f"${knob}"] * len(values), (flow_name, input_key, values)
        for optional in ("scheduler", "shift"):
            assert (optional in found) == (optional in knobs), (flow_name, optional)


def test_every_flow_model_file_exists_in_the_model_paths() -> None:
    paths = {model["path"] for model in MANIFEST["models"]}
    names = {Path(path).name for path in paths}
    ltx = json.loads((PACKAGE / "flows" / "ltx-2.5.json").read_text(encoding="utf-8"))
    for flow in (FLOW, FLOW_EDIT, FLOW_WAN, FLOW_RAPIDO, FLOW_SEEDVR2, FLOW_SEEDVR2_VIDEO, ltx):
        text = json.dumps(flow["graph"])
        for key in ("unet_name", "clip_name", "vae_name", "lora_name", "ckpt_name"):
            for name in re.findall(rf'"{key}": "([^"]+)"', text):
                assert name in names, name


def test_the_skill_is_valid_and_names_the_capability() -> None:
    text = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
    lines = text.split("\n")
    assert lines[0] == "---"
    end = lines.index("---", 1)
    meta: dict[str, str] = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        key, _separator, value = line.partition(":")
        meta[key.strip()] = value.strip()
    assert meta["name"] == "comfy-xl"
    assert DESCRIPTION_MIN <= len(meta["description"]) <= DESCRIPTION_MAX
    headings = [
        line.removeprefix("## ").strip() for line in lines[end + 1 :] if line.startswith("## ")
    ]
    required = ["When to use", "Pieces", "Judging the result", "Pitfalls"]
    assert [heading for heading in headings if heading in required] == required
    assert "comfy-xl.still" in text


def test_the_skill_documents_the_flows_and_the_server() -> None:
    text = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
    for flow in (
        "z-image",
        "qwen-image-edit",
        "wan22-i2v-14b",
        "wan22-i2v-14b-fast",
        "seedvr2",
        "seedvr2-video",
        "ltx-2.5",
    ):
        assert flow in text
    assert "LTX-2.x Community" in text
    assert "US$10M/yr" in text
    assert "--disable-pinned-memory" in text
    assert "GSAP" in text
    assert "Apache-2.0" in text
    assert "GPL-3.0-or-later" in text
    # comfy_args is inert in this registry: runner.py never reads it.
    assert "comfy_args" not in text


def test_the_skill_references_exist() -> None:
    for name in ("flows.md", "server.md", "seeds.md"):
        path = PACKAGE / "references" / name
        assert path.is_file(), name
        assert path.stat().st_size > 0, name


def test_the_skill_teaches_your_own_flow() -> None:
    text = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
    assert "Your own flow" in text
    assert "uploads" in text
    assert "VRAM" in text


LTX25_MODELS = {
    "ltx25-unet": "ltx-2.5-22b-distilled-transformer-bf16.safetensors",
    "ltx25-clip": "gemma4-12b-with-proj-ltx-2.5-bf16.safetensors",
    "ltx25-video-vae": "ltx-2.5-video-vae-bf16.safetensors",
    "ltx25-audio-vae": "ltx-2.5-audio-vae-bf16.safetensors",
}
LTX25_TERMS = "https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2_x"


def test_the_ltx25_models_are_the_non_commercial_lab_files() -> None:
    models = {model["id"]: model for model in MANIFEST["models"]}
    for model_id, name in LTX25_MODELS.items():
        model = models[model_id]
        assert model["spdx"] == "LTX-2.x-Community"
        assert model["commercial_use"] is False
        assert model["requires_acceptance"] is True
        assert model["terms_url"] == LTX25_TERMS
        assert model["url"].startswith("https://huggingface.co/Lightricks/LTX-2.5/resolve/")
        assert model["path"].endswith(name)
        assert "hf_repo" not in model
    assert {"subject": "LTX-2.5", "spdx": "LTX-2.x-Community"} in MANIFEST["licenses"]


def test_the_ltx25_flow_loads_only_the_ltx_models_and_names_its_tier() -> None:
    flow = json.loads((PACKAGE / "flows" / "ltx-2.5.json").read_text(encoding="utf-8"))
    loaded = {
        body["inputs"][key]
        for body in flow["graph"].values()
        for key in body["inputs"]
        if key.endswith("_name") and key != "sampler_name"
    }
    assert loaded == set(LTX25_MODELS.values())
    classes = {body["class_type"] for body in flow["graph"].values()}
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
    vae_files = {
        body["inputs"]["vae_name"]
        for body in flow["graph"].values()
        if body["class_type"] == "VAELoader"
    }
    assert vae_files == {LTX25_MODELS["ltx25-video-vae"], LTX25_MODELS["ltx25-audio-vae"]}
    graph = flow["graph"]
    assert graph["sampler"]["inputs"]["latent_image"] == ["av_latent", 0]
    assert graph["decode"]["inputs"]["samples"] == ["separate", 0]
    assert graph["decode_audio"]["inputs"]["samples"] == ["separate", 1]
    assert flow["uploads"] == ["image"]
    assert "synchronized audio" in flow["about"]
    assert "multishot" in flow["about"]


def test_the_package_version_rose_for_amd() -> None:
    assert MANIFEST["version"] == "0.3.3"
    assert MANIFEST["requires_facet"] == ">=0.1.0b8,<0.2"


def test_the_package_runs_on_amd_as_experimental_with_a_rocm_lock() -> None:
    assert MANIFEST["requirements"]["gpu_vendors"] == ["nvidia", "amd"]
    assert MANIFEST["requirements"]["experimental_vendors"] == ["amd"]
    assert MANIFEST["engine"]["server"]["amd"] == {
        "lock": "rocm.lock",
        "index_url": "https://download.pytorch.org/whl/rocm7.2",
    }
    assert MANIFEST["engine"]["server"]["wsl_launch_extra"] == ["--reserve-vram", "2"]


def test_the_seedvr2_license_row_is_apache_2() -> None:
    licenses = {row["subject"]: row["spdx"] for row in MANIFEST["licenses"]}
    assert licenses["SeedVR2"] == "Apache-2.0"


def test_the_restore_capabilities_are_closed_with_seedvr2_workflows() -> None:
    knobs = ("steps", "cfg", "sampler", "scheduler")
    assert set(RESTORE["inputs"]) == {"source", "image", "workflow", "flow"}
    assert RESTORE_SOURCE["type"] == "path"
    assert RESTORE_SOURCE["required"] is True
    assert set(RESTORE_ITEMS) == {"name", "seed", "width", "height", *knobs}
    _assert_knob_fields(RESTORE_ITEMS, knobs)
    assert RESTORE["inputs"]["workflow"]["type"] == "enum"
    assert RESTORE["inputs"]["workflow"]["values"] == ["seedvr2"]

    assert set(RESTORE_CLIP["inputs"]) == {"image", "workflow", "flow"}
    assert set(RESTORE_CLIP_ITEMS) == {"name", "image", "seed", "width", "height", "length", *knobs}
    _assert_knob_fields(RESTORE_CLIP_ITEMS, knobs)
    assert RESTORE_CLIP_ITEMS["image"]["type"] == "path"
    assert RESTORE_CLIP_ITEMS["image"]["required"] is True
    assert RESTORE_CLIP["inputs"]["workflow"]["type"] == "enum"
    assert RESTORE_CLIP["inputs"]["workflow"]["values"] == ["seedvr2-video"]


def test_the_seedvr2_flows_use_native_nodes_without_text_encoder() -> None:
    expected = {
        "image",
        "width",
        "height",
        "seed",
        "steps",
        "cfg",
        "sampler",
        "scheduler",
        "name",
    }
    for flow, load_node, save_node in (
        (FLOW_SEEDVR2, "LoadImage", "SaveImage"),
        (FLOW_SEEDVR2_VIDEO, "LoadVideo", "SaveVideo"),
    ):
        graph = flow["graph"]
        assert flow["uploads"] == ["image"]
        assert graph["source"]["class_type"] == load_node
        assert graph["save"]["class_type"] == save_node
        assert graph["preprocess"]["class_type"] == "SeedVR2Preprocess"
        assert graph["conditioning"]["class_type"] == "SeedVR2Conditioning"
        assert graph["postprocess"]["class_type"] == "SeedVR2PostProcessing"
        assert graph["unet"]["inputs"]["unet_name"] == Path(LAB_MODELS["seedvr2-unet"][3]).name
        assert graph["vae"]["inputs"]["vae_name"] == Path(LAB_MODELS["seedvr2-vae"][3]).name
        assert "CLIPLoader" not in json.dumps(graph)
        assert set(re.findall(r'"\$([a-z_]+)"', json.dumps(graph))) == expected


def test_the_seedvr2_flows_correct_colour_with_lab() -> None:
    for flow in (FLOW_SEEDVR2, FLOW_SEEDVR2_VIDEO):
        assert flow["graph"]["postprocess"]["inputs"]["color_correction_method"] == "lab"


def test_the_skill_states_the_18gb_seedvr2_requirement_and_fallback() -> None:
    flat = " ".join((PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8").split())
    assert "18 GB of VRAM" in flat
    assert "8 GB lab card cannot run this tier" in flat
    assert "no silent OOM" in flat
    assert "RelayVSR X2" in flat
    assert "restore_vram" in flat


def test_the_edit_flow_is_the_2511_drop_in() -> None:
    assert "2511" in FLOW_EDIT["about"]
    assert "Apache-2.0" in FLOW_EDIT["about"]


def _load_comfyclient() -> Any:
    spec = importlib.util.spec_from_file_location("comfyclient", ROOT / "lib" / "comfyclient.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


COMFYCLIENT = _load_comfyclient()

#: Each workflow enum value with the flow file that implements it.
FLOW_FOR_WORKFLOW = {
    ("still", "z-image"): "z-image.json",
    ("clip", "wan22-i2v-14b"): "wan22-i2v-14b.json",
    ("clip", "wan22-i2v-14b-fast"): "wan22-i2v-14b-fast.json",
    ("clip", "ltx-2.5"): "ltx-2.5.json",
    ("restore", "seedvr2"): "seedvr2.json",
    ("restore-clip", "seedvr2-video"): "seedvr2-video.json",
}

#: The models each workflow value loads: the core gates only these, so a
#: free flow never needs another flow's licence. The edit capability runs
#: the fixed qwen-image-edit flow, which has no workflow enum to map.
FLOW_MODELS = {
    ("still", "z-image"): [
        "z-image-unet",
        "z-image-base-qwen-clip",
        "z-image-base-vae",
    ],
    ("clip", "wan22-i2v-14b"): [
        "wan14b-high-unet",
        "wan14b-low-unet",
        "wan14b-clip",
        "wan14b-vae",
    ],
    ("clip", "wan22-i2v-14b-fast"): [
        "wan14b-high-unet",
        "wan14b-low-unet",
        "wan14b-clip",
        "wan14b-vae",
        "wan14b-lightx2v-high",
        "wan14b-lightx2v-low",
    ],
    ("clip", "ltx-2.5"): [
        "ltx25-unet",
        "ltx25-clip",
        "ltx25-video-vae",
        "ltx25-audio-vae",
    ],
    ("restore", "seedvr2"): ["seedvr2-unet", "seedvr2-vae"],
    ("restore-clip", "seedvr2-video"): ["seedvr2-unet", "seedvr2-vae"],
}

#: Workflow values whose flows load no model needing licence acceptance.
FREE_WORKFLOWS = [
    ("still", "z-image"),
    ("clip", "wan22-i2v-14b"),
    ("clip", "wan22-i2v-14b-fast"),
    ("restore", "seedvr2"),
    ("restore-clip", "seedvr2-video"),
]


def _declared_model_files(ids: list[str]) -> set[str]:
    by_id = {model["id"]: model for model in MANIFEST["models"]}
    return {Path(by_id[model_id]["path"]).name for model_id in ids}


def _loaded_model_files(flow: dict[str, Any]) -> set[str]:
    return {str(value) for _key, value in COMFYCLIENT.model_inputs(flow["graph"])}


def _manifest_flow_ids(capability: str, workflow: str) -> list[str]:
    return MANIFEST["capabilities"][capability]["flow_models"][workflow]


def _unlisted_loads(flow: dict[str, Any], capability: str, workflow: str) -> set[str]:
    """The model files the flow loads that its workflow value does not declare."""
    declared = _declared_model_files(_manifest_flow_ids(capability, workflow))
    return _loaded_model_files(flow) - declared


@pytest.mark.parametrize(("capability", "workflow"), sorted(FLOW_FOR_WORKFLOW))
def test_each_workflow_value_declares_its_flow_models(capability: str, workflow: str) -> None:
    values = MANIFEST["capabilities"][capability]["inputs"]["workflow"]["values"]
    declared = MANIFEST["capabilities"][capability].get("flow_models", {})
    assert set(declared) == set(values), capability
    assert declared[workflow] == FLOW_MODELS[(capability, workflow)]


@pytest.mark.parametrize(("capability", "workflow"), sorted(FLOW_FOR_WORKFLOW))
def test_each_flow_loads_only_its_declared_models(capability: str, workflow: str) -> None:
    name = FLOW_FOR_WORKFLOW[(capability, workflow)]
    flow = json.loads((PACKAGE / "flows" / name).read_text(encoding="utf-8"))
    declared = _declared_model_files(_manifest_flow_ids(capability, workflow))
    assert _unlisted_loads(flow, capability, workflow) == set()
    assert declared <= _loaded_model_files(flow)


@pytest.mark.parametrize("path", sorted((PACKAGE / "flows").glob("*.json")), ids=lambda p: p.name)
def test_every_flow_file_loads_only_package_models(path: Path) -> None:
    """Every flow file, mapped or fixed, loads only files the package declares."""
    flow = json.loads(path.read_text(encoding="utf-8"))
    package_files = {Path(model["path"]).name for model in MANIFEST["models"]}
    assert _loaded_model_files(flow) <= package_files, path.name


@pytest.mark.parametrize(("capability", "workflow"), FREE_WORKFLOWS)
def test_free_flows_declare_no_acceptance_model(capability: str, workflow: str) -> None:
    by_id = {model["id"]: model for model in MANIFEST["models"]}
    declared = _manifest_flow_ids(capability, workflow)
    assert declared
    for model_id in declared:
        assert by_id[model_id]["requires_acceptance"] is False, model_id


def test_the_ltx_flow_declares_its_capped_models() -> None:
    by_id = {model["id"]: model for model in MANIFEST["models"]}
    declared = FLOW_MODELS[("clip", "ltx-2.5")]
    assert declared == [
        "ltx25-unet",
        "ltx25-clip",
        "ltx25-video-vae",
        "ltx25-audio-vae",
    ]
    for model_id in declared:
        assert by_id[model_id]["requires_acceptance"] is True, model_id


def test_a_flow_loading_an_undeclared_restricted_model_is_caught() -> None:
    flow = json.loads((PACKAGE / "flows" / "wan22-i2v-14b.json").read_text(encoding="utf-8"))
    assert _unlisted_loads(flow, "clip", "wan22-i2v-14b") == set()
    graph = dict(flow["graph"])
    graph["smuggled"] = {
        "class_type": "UNETLoader",
        "inputs": {"unet_name": "ltx-2.5-22b-distilled-transformer-bf16.safetensors"},
    }
    smuggled = {"graph": graph}
    assert _unlisted_loads(smuggled, "clip", "wan22-i2v-14b") == {
        "ltx-2.5-22b-distilled-transformer-bf16.safetensors"
    }


def test_the_edit_flow_gates_only_its_qwen_models() -> None:
    by_id = {model["id"]: model for model in MANIFEST["models"]}
    declared = MANIFEST["capabilities"]["edit"]["models"]
    assert declared == ["qwen-edit-unet", "qwen-edit-clip", "qwen-edit-vae"]
    for model_id in declared:
        assert by_id[model_id]["requires_acceptance"] is False, model_id
    flow = json.loads((PACKAGE / "flows" / "qwen-image-edit.json").read_text(encoding="utf-8"))
    assert _loaded_model_files(flow) == _declared_model_files(declared)
