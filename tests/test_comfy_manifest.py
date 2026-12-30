"""The comfy manifest: the server pin, the thirteen models and the prompt guard.

The registry suite runs without the core, so the checks here read the
manifest and the flow as data. The closed item set pins what the core turns
into ``invalid_input``: each capability's items are pinned exactly, so a
piece that adds a key the manifest does not declare is rejected before
anything runs. The guard is
the manifest's own ``pattern``, applied the way ``facetmedia.schema`` applies
it (``re.fullmatch``), and the four lab-approved prompts are its regression
test.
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
from facetmedia.registry_types import admits_facet
from facetmedia.schema import validate

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "comfy"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
FLOW = json.loads((PACKAGE / "flows" / "z-image-turbo.json").read_text(encoding="utf-8"))
FLOW_KLEIN = json.loads((PACKAGE / "flows" / "flux2-klein-4b.json").read_text(encoding="utf-8"))
FLOW_IMG2IMG = json.loads(
    (PACKAGE / "flows" / "flux2-klein-img2img.json").read_text(encoding="utf-8")
)
FLOW_FLUX3 = json.loads((PACKAGE / "flows" / "flux3-klein.json").read_text(encoding="utf-8"))
FLOW_FLUX3_EDIT = json.loads(
    (PACKAGE / "flows" / "flux3-klein-edit.json").read_text(encoding="utf-8")
)
FLOW_WAN = json.loads((PACKAGE / "flows" / "wan22-i2v.json").read_text(encoding="utf-8"))
CAPABILITY = MANIFEST["capabilities"]["still"]
EDIT = MANIFEST["capabilities"]["edit"]
#: The core validates a piece only for a package it admits; comfy 0.4.0
#: requires facet 0.1.0b7, so an older installed core skips those tests.
CORE_ADMITS_COMFY = admits_facet(MANIFEST["requires_facet"])
NEEDS_CORE_0_1_0B7 = pytest.mark.skipif(
    not CORE_ADMITS_COMFY,
    reason="needs facet core 0.1.0b7: the installed core does not admit comfy 0.4.0",
)
CLIP = MANIFEST["capabilities"]["clip"]
IMAGE = CAPABILITY["inputs"]["image"]
ITEMS = IMAGE["items"]
EDIT_ITEMS = EDIT["inputs"]["image"]["items"]
EDIT_SOURCE = EDIT["inputs"]["source"]
CLIP_ITEMS = CLIP["inputs"]["image"]["items"]
GUARD = re.compile(ITEMS["prompt"]["pattern"])

#: The requirements and image defaults the manifest declares.
RAM_GB = 16
DISK_GB = 48
DEFAULT_WIDTH = 1344
DEFAULT_HEIGHT = 768
DEFAULT_CLIP_WIDTH = 1280
DEFAULT_CLIP_HEIGHT = 704
DEFAULT_CLIP_LENGTH = 49
#: The one side a piece may give: the runner derives the other from the source.
GIVEN_WIDTH = 1280
#: Extra reference images beside the piece's source: ``image2`` to ``image10``.
MAX_EXTRA_IMAGES = 9
KLEIN_STEPS = 4
CFG = 1
KLEIN_CFG = 1
FLUX3_STEPS = 16
FLUX3_CFG = 1
FLUX3_SAMPLER = "euler"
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
#: The FLUX 3 flows pin the scheduler to BFL's literal "simple", as its official workflow does.
PINNED_SCHEDULERS = {"flux3-klein": "simple", "flux3-klein-edit": "simple"}
#: Every flow's sampling knobs: the default each placeholder falls back to.
FLOW_KNOBS = {
    "z-image-turbo": {
        "steps": 8,
        "cfg": 1,
        "sampler": "res_multistep",
        "scheduler": "simple",
        "shift": 3,
    },
    "flux2-klein-4b": {"steps": 4, "cfg": 1, "sampler": "euler"},
    "flux2-klein-img2img": {"steps": 4, "cfg": 1, "sampler": "euler"},
    "flux3-klein": {"steps": 16, "cfg": 1, "sampler": "euler"},
    "flux3-klein-edit": {"steps": 16, "cfg": 1, "sampler": "euler"},
    "wan22-i2v": {
        "steps": 20,
        "cfg": 5,
        "sampler": "uni_pc",
        "scheduler": "simple",
        "shift": 8,
    },
    "wan22-i2v-fast": {
        "steps": 4,
        "cfg": 1,
        "sampler": "euler",
        "scheduler": "simple",
        "shift": 8,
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

#: The four prompts of the lab's approved z-image-turbo piece.
LAB_PROMPTS = (
    "Misty pine forest at dawn, soft volumetric light through the trees, muted teal and "
    "amber palette, wide establishing shot, large empty area of fog on the left side, "
    "cinematic, calm",
    "Editorial flat illustration of a woman reading a book under a desk lamp, surrounded "
    "by floating geometric shapes, limited palette of deep blue, coral and cream, subtle "
    "paper grain texture, clean shapes",
    "Studio product photograph of a handmade matte ceramic coffee cup on a raw concrete "
    "surface, soft window light from the left, shallow depth of field, 85mm lens, steam "
    "rising",
    "Loose watercolor painting of a colonial street in a small Andean town, colorful "
    "facades with wooden balconies, cobblestones, green mountains in the background, "
    "visible paper texture and pigment blooms",
)

#: The prompt of the lab's approved img2img piece.
LAB_EDIT_PROMPT = (
    "Edit the reference image into a two-color linocut print in deep indigo and warm cream. "
    "Preserve the woman reading under the desk lamp, the framing, and the large geometric "
    "shapes. Use rough carved edges and visible paper grain. Do not add lettering or symbols."
)

#: The prompts of the lab's approved clip piece: movement inside the frame.
LAB_CLIP_PROMPTS = (
    "Fog drifting slowly between the pine trees at dawn, soft light rays shifting through "
    "the mist, very slow camera push in, calm and quiet, cinematic",
    "Steam rising and curling gently from the ceramic coffee cup, soft window light, static "
    "camera, shallow depth of field, calm product shot",
    "Slow camera pan to the right along the colonial street, clouds drifting over the green "
    "mountains, watercolor painting style preserved, gentle movement",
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

#: The thirteen models the lab's clone holds, pinned by sha256, size and path.
#: ``flux2-qwen-clip`` shares the z-image clip's file and ``flux3-klein-vae``
#: shares the flux2 vae's file: pull downloads each once.
LAB_MODELS = {
    "z-image-turbo-unet": (
        "be517ebd47c912a5626a588e1aeea43e6be4a43c0cdcd2b48a2a780d9f358635",
        6201001296,
        "z-image-turbo-unet/z_image_turbo_int8_convrot.safetensors",
    ),
    "z-image-qwen-clip": (
        "72450b19758172c5a7273cf7de729d1c17e7f434a104a00167624cba94f68f15",
        5631994051,
        "z-image-qwen-clip/qwen_3_4b_fp8_mixed.safetensors",
    ),
    "z-image-vae": (
        "afc8e28272cd15db3919bacdb6918ce9c1ed22e96cb12c4d5ed0fba823529e38",
        335304388,
        "z-image-vae/ae.safetensors",
    ),
    "flux2-klein-unet": (
        "ec3d4e733a771f61c052fb4856c48b336c55eaf2c65487c2a1faeb9bbda7a343",
        7751105712,
        "flux2-klein-unet/flux-2-klein-4b.safetensors",
    ),
    "flux2-qwen-clip": (
        "72450b19758172c5a7273cf7de729d1c17e7f434a104a00167624cba94f68f15",
        5631994051,
        "z-image-qwen-clip/qwen_3_4b_fp8_mixed.safetensors",
    ),
    "flux3-qwen3vl-clip": (
        "54bd5144df0bbc25dd6ccadfcb826b521445a1b06ae5a42570bdd2974ca87094",
        5242467968,
        "flux3-qwen3vl-clip/qwen3vl_4b_fp8_scaled.safetensors",
    ),
    "flux2-klein-vae": (
        "868fe7b343cc8f3a19dbcfcafbc3d5f888802be3f89bd81b65b3621a066ce8f3",
        336211292,
        "flux2-klein-vae/flux2-vae.safetensors",
    ),
    "flux3-klein-unet": (
        "847d8933548afd93df4af2cac2498e70891bf28d9dae06d695f536992e168fe2",
        5827874779,
        "flux3-klein-unet/flux3-image-klein-int8-convrot.safetensors",
    ),
    "flux3-klein-vae": (
        "868fe7b343cc8f3a19dbcfcafbc3d5f888802be3f89bd81b65b3621a066ce8f3",
        336211292,
        "flux2-klein-vae/flux2-vae.safetensors",
    ),
    "wan2v2-unet": (
        "a83f54a2450d5471e5721e59ab556afa2d8793e30280713e3796b254c5286b48",
        5277255650,
        "wan2v2-unet/Wan2_2-TI2V-5B_fp8_e4m3fn_scaled_KJ.safetensors",
    ),
    "wan2v2-vae": (
        "e40321bd36b9709991dae2530eb4ac303dd168276980d3e9bc4b6e2b75fed156",
        1409400960,
        "wan2v2-vae/wan2.2_vae.safetensors",
    ),
    "wan2v2-clip": (
        "c3355d30191f1f066b26d93fba017ae9809dce6c627dda5f6a66eaa651204f68",
        6735906897,
        "wan2v2-clip/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
    ),
    "wan2v2-fastwan-lora": (
        "79290493711b022e1c6e655d803715cd8a91a75cdb139856cad46f354e2f681c",
        660874456,
        "wan2v2-fastwan-lora/Wan2_2_5B_FastWanFullAttn_lora_rank_128_bf16.safetensors",
    ),
}

#: The Hugging Face repo prefix each model's url must carry.
Z_IMAGE_REPO = (
    "https://huggingface.co/Comfy-Org/Z-Image-Turbo/resolve/"
    "6fc90a3b1b653e935a0d175e260736de25b84df5/"
)
FLUX2_REPO = (
    "https://huggingface.co/Comfy-Org/Flux-2-Klein-4B/resolve/"
    "5b3abca5c0dc1ecd4eaf3340868d09063fc1c965/"
)
QWEN3VL_REPO = (
    "https://huggingface.co/Comfy-Org/Qwen3-VL/resolve/6676014092425d9eb192d4f2974b5f04d5d6ca02/"
)
FLUX3_REPO = (
    "https://huggingface.co/black-forest-labs/flux-3-image-klein-comfy/resolve/"
    "09192d1abae1e57e1a2fcbc5b701cd1d9e2abd51/"
)
WAN_REPO = (
    "https://huggingface.co/Comfy-Org/Wan-2.2/resolve/ee6f4a40737a995bf5818954cfce6d59443b0f04/"
)
KIJAI_REPO = (
    "https://huggingface.co/Kijai/WanVideo_comfy_fp8_scaled/resolve/"
    "033a4e487f60220b3d6e469599a6aebc46e13cee/"
)
FASTWAN_REPO = (
    "https://huggingface.co/Kijai/WanVideo_comfy/resolve/8260d429d19fd7a72304cad059160b95d843913f/"
)
MODEL_REPOS = {
    "z-image-turbo-unet": Z_IMAGE_REPO,
    "z-image-qwen-clip": Z_IMAGE_REPO,
    "z-image-vae": Z_IMAGE_REPO,
    "flux2-klein-unet": FLUX2_REPO,
    "flux2-qwen-clip": Z_IMAGE_REPO,
    "flux2-klein-vae": FLUX2_REPO,
    "flux3-klein-unet": FLUX3_REPO,
    "flux3-klein-vae": FLUX3_REPO,
    "flux3-qwen3vl-clip": QWEN3VL_REPO,
    "wan2v2-unet": KIJAI_REPO,
    "wan2v2-vae": WAN_REPO,
    "wan2v2-clip": WAN_REPO,
    "wan2v2-fastwan-lora": FASTWAN_REPO,
}


def test_index_lists_the_comfy_package() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "comfy" in names


def test_the_package_declares_the_shared_comfy_client() -> None:
    assert MANIFEST["uses"] == ["comfyclient"]
    assert (ROOT / "lib" / "comfyclient.py").is_file()


def test_the_package_is_the_image_facet_with_still_edit_and_clip() -> None:
    assert MANIFEST["name"] == "comfy"
    assert MANIFEST["facet"] == "image"
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert sorted(MANIFEST["capabilities"]) == ["clip", "edit", "still"]
    assert CAPABILITY["kind"] == "image"
    assert CAPABILITY["preview"]["viewer"] == "image"
    assert CLIP["kind"] == "video"
    assert CLIP["preview"]["viewer"] == "video"


def test_the_server_is_the_pinned_comfyui_launched_on_the_free_port() -> None:
    engine = MANIFEST["engine"]
    assert engine["type"] == "python-env"
    assert engine["python"] == "3.12"
    server = engine["server"]
    assert server["repo"] == "https://github.com/comfyanonymous/ComfyUI.git"
    assert server["rev"] == "96489a738aa2b10cf8505d63348543d5d9e0595a"
    assert server["requirements"] == "requirements.txt"
    assert server["launch"][:2] == ["python", "main.py"]
    assert "--listen" in server["launch"]
    # Without it the Wan flow peaked at 18 of 19 GB of RAM.
    assert "--disable-pinned-memory" in server["launch"]
    assert any("{{port}}" in token for token in server["launch"])
    assert server["health_url"] == "http://127.0.0.1:{{port}}/system_stats"


def test_the_requirements_are_one_gpu_job() -> None:
    requirements = MANIFEST["requirements"]
    assert requirements["gpu"] is True
    assert requirements["ram_gb"] == RAM_GB
    assert requirements["disk_gb"] == DISK_GB
    # The core's defaults are exactly this: one heavy job at a time, on linux.
    assert "exclusive" not in requirements
    assert "platforms" not in requirements


#: Every model id with its license tier: the two FLUX 3 rows are the
#: revenue-capped FLUX Kommunity rows, everything else is uncapped Apache-2.0.
LAB_LICENSES = {
    "z-image-turbo-unet": ("Apache-2.0", True, False),
    "z-image-qwen-clip": ("Apache-2.0", True, False),
    "z-image-vae": ("Apache-2.0", True, False),
    "flux2-klein-unet": ("Apache-2.0", True, False),
    "flux2-qwen-clip": ("Apache-2.0", True, False),
    "flux2-klein-vae": ("Apache-2.0", True, False),
    "flux3-qwen3vl-clip": ("Apache-2.0", True, False),
    "wan2v2-unet": ("Apache-2.0", True, False),
    "wan2v2-vae": ("Apache-2.0", True, False),
    "wan2v2-clip": ("Apache-2.0", True, False),
    "wan2v2-fastwan-lora": ("Apache-2.0", True, False),
    "flux3-klein-unet": ("FLUX-Kommunity-NC", False, True),
    "flux3-klein-vae": ("FLUX-Kommunity-NC", False, True),
}


def test_the_thirteen_models_are_the_lab_files() -> None:
    models = {model["id"]: model for model in MANIFEST["models"]}
    assert set(models) == set(LAB_MODELS) == set(LAB_LICENSES)
    for model_id, (sha256, size, path) in LAB_MODELS.items():
        model = models[model_id]
        assert model["sha256"] == sha256
        assert model["bytes"] == size
        assert model["path"] == path
        spdx, commercial, acceptance = LAB_LICENSES[model_id]
        assert model["spdx"] == spdx, model_id
        assert model["commercial_use"] is commercial, model_id
        assert model["requires_acceptance"] is acceptance, model_id
        assert model["url"].startswith(MODEL_REPOS[model_id])
        # Per-file entries: an HF entry would download the whole revision.
        assert "hf_repo" not in model
    capped = [model_id for model_id, (_, commercial, _) in LAB_LICENSES.items() if not commercial]
    assert capped == ["flux3-klein-unet", "flux3-klein-vae"]


def test_the_package_is_at_version_0_6_5() -> None:
    assert MANIFEST["version"] == "0.6.6"
    assert MANIFEST["name"] == "comfy"
    assert MANIFEST["requires_facet"] == ">=0.1.0b8,<0.2"


def test_the_package_runs_on_nvidia_and_amd_with_a_rocm_lock() -> None:
    assert MANIFEST["requirements"]["gpu_vendors"] == ["nvidia", "amd"]
    assert "experimental_vendors" not in MANIFEST["requirements"]
    assert MANIFEST["engine"]["server"]["amd"] == {
        "lock": "rocm.lock",
        "index_url": "https://download.pytorch.org/whl/rocm7.2",
    }
    assert MANIFEST["engine"]["server"]["wsl_launch_extra"] == [
        "--reserve-vram",
        "2",
        "--disable-smart-memory",
    ]


MEASURED_DURATIONS = (
    "3 min 38 s",
    "3 min 26 s",
    "4 min 24 s",
    "83 to 109 s",
    "241 to 258 s",
    "83 a 109 s",
    "241 a 258 s",
    "900 s",
    "115 s",
    "233 s",
    "306 s",
    "268 s",
    "242 s",
    "265 s",
    "51 s",
    "69 s",
    "74 s",
    "96 s",
    "163 s",
    "202 s",
    "195 s",
    "126 s",
    "269 s",
    "420 s",
    "281 s",
    "790 s",
    "4 to 5 minutes",
    "one minute",
)
DURATION_FIGURE = re.compile(r"\d+(\.\d+)?\s*(s|sec|secs|seconds|min)\b")


def test_no_comfy_summary_quotes_a_duration_that_was_not_measured() -> None:
    """Each comfy summary, its Spanish twin and the edit workflow text quote only measured times."""
    texts: dict[str, str] = {}
    for name in ("still", "edit", "clip"):
        capability = MANIFEST["capabilities"][name]
        texts[f"{name}.summary"] = capability["summary"]
        texts[f"{name}.i18n.es.summary"] = capability["i18n"]["es"]["summary"]
    texts["edit.inputs.workflow.description"] = MANIFEST["capabilities"]["edit"]["inputs"][
        "workflow"
    ]["description"]
    for where, text in texts.items():
        assert not re.search(r"~\s*\d", text), where
        rest = text
        for measured in MEASURED_DURATIONS:
            rest = rest.replace(measured, "")
        assert not DURATION_FIGURE.search(rest), f"{where}: {rest!r}"


@pytest.mark.parametrize("capability", ["still", "edit", "clip"])
def test_every_flow_capability_declares_its_own_flow_input(capability: str) -> None:
    """The core gates an own flow by the models it loads only with this key."""
    assert MANIFEST["capabilities"][capability]["own_flow_input"] == "flow"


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
    assert set(ITEMS) == {"name", "prompt", "seed", "width", "height", "bbox", *KNOB_FIELDS}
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
    for items in (ITEMS, EDIT_ITEMS, CLIP_ITEMS):
        for side in ("width", "height"):
            field = items[side]
            assert field["type"] == "integer", side
            assert field["multiple_of"] == SIDE_MULTIPLE, side
            # The core also checks the declared bounds against the divisor.
            for bound in ("min", "max"):
                assert field[bound] % SIDE_MULTIPLE == 0, (side, bound)


def test_the_still_workflow_is_an_enum_defaulting_to_the_free_flow() -> None:
    workflow = CAPABILITY["inputs"]["workflow"]
    assert workflow["type"] == "enum"
    assert workflow["values"] == ["z-image-turbo", "flux3-klein", "flux2-klein-4b"]
    assert workflow["default"] == "flux2-klein-4b"
    assert "Omitting it uses flux2-klein-4b." in workflow["description"]
    assert "flux3-klein" in workflow["description"]
    assert "uncapped" in workflow["description"]


def test_the_huggingface_token_is_an_optional_secret_for_the_gated_flux3_files() -> None:
    secrets = {entry["name"]: entry for entry in MANIFEST["secrets"]}
    token = secrets["huggingface-token"]
    assert token["required"] is False
    assert token["link"] == "https://huggingface.co/settings/tokens"
    assert "never lives in the repo" in token["description"]
    assert "Read access" in token["obtain"]
    assert "FLUX 3 klein" in token["obtain"]


def test_the_still_bbox_is_an_optional_patternless_string() -> None:
    bbox = ITEMS["bbox"]
    assert bbox["type"] == "string"
    assert bbox["required"] is False
    # Boxes name what goes where and may carry any word: no guard pattern.
    assert "pattern" not in bbox
    assert "default" not in bbox
    assert "0-1000" in bbox["description"] or "1000" in bbox["description"]


def test_every_capability_takes_an_optional_flow() -> None:
    assert set(CAPABILITY["inputs"]) == {"image", "workflow", "flow"}
    for capability in (CAPABILITY, EDIT, CLIP):
        flow = capability["inputs"]["flow"]
        assert flow["type"] == "path"
        assert flow["required"] is False
    assert "Exclusive with workflow" in CAPABILITY["inputs"]["flow"]["description"]
    assert "Exclusive with workflow" in CLIP["inputs"]["flow"]["description"]


@NEEDS_CORE_0_1_0B7
def test_the_edit_capability_is_an_image_from_a_reference() -> None:
    assert EDIT["kind"] == "image"
    assert EDIT["preview"]["viewer"] == "image"
    assert EDIT_SOURCE["type"] == "path"
    assert EDIT_SOURCE["required"] is True
    assert set(EDIT["inputs"]) == {"source", "images", "image", "workflow", "flow"}


def test_the_edit_images_are_an_optional_capped_array_of_paths() -> None:
    images = EDIT["inputs"]["images"]
    assert images["type"] == "array"
    assert images["required"] is False
    assert images["max_items"] == MAX_EXTRA_IMAGES
    assert "image2" in images["description"]
    assert "pattern" not in images


@NEEDS_CORE_0_1_0B7
def test_the_edit_entries_have_the_still_shape_and_defaults() -> None:
    assert set(EDIT_ITEMS) == {
        "name",
        "prompt",
        "seed",
        "width",
        "height",
        "steps",
        "cfg",
        "sampler",
        "bbox",
    }
    # The img2img flow carries no scheduler and no shift.
    _assert_knob_fields(EDIT_ITEMS, ("steps", "cfg", "sampler"))
    assert EDIT_ITEMS["prompt"]["pattern"] == ITEMS["prompt"]["pattern"]
    assert "default" not in EDIT_ITEMS["width"]
    assert "default" not in EDIT_ITEMS["height"]
    for side in ("width", "height"):
        assert EDIT_ITEMS[side]["min"] == ITEMS[side]["min"]
        assert EDIT_ITEMS[side]["max"] == ITEMS[side]["max"]
    assert EDIT["inputs"]["image"]["min_items"] == 1
    # The method is reference-guided: no denoise or strength knob, in either flow.
    assert EDIT["inputs"]["workflow"]["values"] == ["flux3-klein-edit", "flux2-klein-img2img"]
    assert "denoise" not in EDIT["inputs"]


def test_the_edit_flow_guides_the_latent_from_the_uploaded_image() -> None:
    graph = FLOW_IMG2IMG["graph"]
    assert graph["source"]["class_type"] == "LoadImage"
    assert graph["source"]["inputs"]["image"] == "$image"
    assert graph["reference"]["class_type"] == "ReferenceLatent"
    assert graph["reference"]["inputs"]["conditioning"] == ["positive_text", 0]
    assert graph["guider"]["inputs"]["positive"] == ["reference", 0]
    assert FLOW_IMG2IMG["uploads"] == ["image"]
    assert "denoise" not in json.dumps(graph)
    assert "denoise" not in json.dumps(FLOW_IMG2IMG["params"])
    placeholders = set(re.findall(r'"\$([a-z]+)"', json.dumps(graph)))
    assert placeholders == {
        "image",
        "prompt",
        "seed",
        "width",
        "height",
        "steps",
        "cfg",
        "sampler",
        "name",
    }


def test_the_edit_workflow_is_an_enum_defaulting_to_the_free_flow() -> None:
    workflow = EDIT["inputs"]["workflow"]
    assert workflow["type"] == "enum"
    assert workflow["values"] == ["flux3-klein-edit", "flux2-klein-img2img"]
    assert workflow["default"] == "flux2-klein-img2img"
    assert "FLUX Kommunity" in workflow["description"]
    assert "Apache-2.0" in workflow["description"]
    assert "uncapped commercial use" in workflow["description"]
    assert "no denoise control" in workflow["description"]


def test_the_edit_flow_models_map_each_flow_to_its_licence_models() -> None:
    assert EDIT["flow_models"] == {
        "flux3-klein-edit": ["flux3-klein-unet", "flux3-klein-vae", "flux3-qwen3vl-clip"],
        "flux2-klein-img2img": ["flux2-klein-unet", "flux2-klein-vae", "flux2-qwen-clip"],
    }


def test_the_edit_flow_input_says_it_is_exclusive_with_workflow() -> None:
    assert "Exclusive with workflow" in EDIT["inputs"]["flow"]["description"]


def test_the_edit_flow_loads_the_klein_models() -> None:
    graph = FLOW_IMG2IMG["graph"]
    assert graph["unet"]["inputs"]["unet_name"] == Path(LAB_MODELS["flux2-klein-unet"][2]).name
    assert graph["clip"]["inputs"]["clip_name"] == Path(LAB_MODELS["flux2-qwen-clip"][2]).name
    assert graph["vae"]["inputs"]["vae_name"] == Path(LAB_MODELS["flux2-klein-vae"][2]).name
    assert FLOW_IMG2IMG["params"]["steps"] == KLEIN_STEPS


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
            "name": "letria-anim-c",
            "image": "letria-plate.png",
            "prompt": PLATE_PROMPT,
            "negative": PLATE_NEGATIVE,
            "seed": 11,
            "width": 1280,
            "height": 736,
            "length": 49,
        }
    )


def test_a_negative_naming_text_and_subtitles_validates() -> None:
    assert "text, subtitles" in PLATE_NEGATIVE
    assert "pattern" not in CLIP_ITEMS["negative"]
    _assert_valid_clip_entry(
        {
            "name": "bosque-niebla",
            "image": "fondo-video.png",
            "prompt": LAB_CLIP_PROMPTS[0],
            "negative": "static, blur, text, subtitles",
            "seed": 51,
        }
    )


def test_the_skill_teaches_the_engraved_plate_recipe() -> None:
    text = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
    assert "Animating an engraved plate" in text
    assert "wan22-i2v" in text
    assert PLATE_PROMPT in text
    assert PLATE_NEGATIVE in text


def test_the_skill_plate_example_validates() -> None:
    text = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```toml\n(.*?)```", text, re.DOTALL)
    pieces = [tomllib.loads(block) for block in blocks]
    matches = [
        entry
        for piece in pieces
        for entry in piece.get("inputs", {}).get("image", [])
        if entry.get("name") == "letria-anim-c"
    ]
    assert len(matches) == 1
    entry = matches[0]
    assert entry["image"] == "letria-plate.png"
    assert entry["prompt"] == PLATE_PROMPT
    assert entry["negative"] == PLATE_NEGATIVE
    assert (entry["seed"], entry["width"], entry["height"], entry["length"]) == (11, 1280, 736, 49)
    _assert_valid_clip_entry(entry)


@NEEDS_CORE_0_1_0B7
def test_an_edit_entry_without_a_size_reaches_the_runner(tmp_path: Path) -> None:
    """facet fills no size into an edit: the runner sizes it from the source."""
    (tmp_path / "source.png").write_bytes(b"png")
    piece = {
        "source": "source.png",
        "image": [{"name": "out", "prompt": "a quiet forest", "seed": 1}],
    }
    values = validate(facet_capability("comfy.edit"), piece, tmp_path)
    assert values["image"] == [{"name": "out", "prompt": "a quiet forest", "seed": 1}]


@NEEDS_CORE_0_1_0B7
def test_an_edit_entry_with_images_and_bbox_reaches_the_runner(tmp_path: Path) -> None:
    """The unified edit takes extra references and boxes through validation."""
    (tmp_path / "source.png").write_bytes(b"png")
    (tmp_path / "second.png").write_bytes(b"png")
    piece = {
        "source": "source.png",
        "images": ["second.png"],
        "image": [
            {"name": "out", "prompt": "a quiet forest", "seed": 1, "bbox": "[0, 0, 500, 500] pond"}
        ],
    }
    values = validate(facet_capability("comfy.edit"), piece, tmp_path)
    assert values["images"] == [str(tmp_path / "second.png")]
    assert values["image"][0]["bbox"] == "[0, 0, 500, 500] pond"


@NEEDS_CORE_0_1_0B7
def test_an_edit_entry_with_one_size_keeps_only_that_one(tmp_path: Path) -> None:
    """A given width validates and the height stays omitted for the runner."""
    (tmp_path / "source.png").write_bytes(b"png")
    piece = {
        "source": "source.png",
        "image": [{"name": "out", "prompt": "a quiet forest", "seed": 1, "width": GIVEN_WIDTH}],
    }
    entry = validate(facet_capability("comfy.edit"), piece, tmp_path)["image"][0]
    assert entry["width"] == GIVEN_WIDTH
    assert "height" not in entry


@NEEDS_CORE_0_1_0B7
def test_a_clip_entry_without_a_size_reaches_the_runner(tmp_path: Path) -> None:
    """facet fills no size into a clip: the runner sizes it from the frame."""
    (tmp_path / "frame.png").write_bytes(b"png")
    piece = {"image": [{"name": "clip", "image": "frame.png", "prompt": "fog drifting", "seed": 1}]}
    entry = validate(facet_capability("comfy.clip"), piece, tmp_path)["image"][0]
    assert entry["image"].endswith("frame.png")
    assert "width" not in entry
    assert "height" not in entry


@NEEDS_CORE_0_1_0B7
def test_a_still_entry_still_takes_the_fixed_frame(tmp_path: Path) -> None:
    """Text-to-image is unchanged: nothing given is a fixed 1344x768."""
    piece = {"image": [{"name": "out", "prompt": "a quiet forest", "seed": 1}]}
    entry = validate(facet_capability("comfy.still"), piece, tmp_path)["image"][0]
    assert (entry["width"], entry["height"]) == (DEFAULT_WIDTH, DEFAULT_HEIGHT)


def test_the_clip_workflow_is_the_wan_enum() -> None:
    workflow = CLIP["inputs"]["workflow"]
    assert workflow["type"] == "enum"
    assert workflow["values"] == ["wan22-i2v", "wan22-i2v-fast"]
    assert "default" not in workflow
    assert "wan22-i2v" in workflow["description"]
    assert "draft" in workflow["description"]


@pytest.mark.parametrize("word", GUARD_WORDS)
def test_the_guard_rejects_every_data_word(word: str) -> None:
    assert GUARD.fullmatch(f"A quiet {word} in the scene") is None
    assert GUARD.fullmatch(word.upper()) is None


def test_the_guard_rejects_a_data_word_in_caps() -> None:
    assert GUARD.fullmatch("A CHART") is None


@pytest.mark.parametrize("prompt", LAB_PROMPTS)
def test_the_guard_accepts_the_four_lab_prompts(prompt: str) -> None:
    assert GUARD.fullmatch(prompt) is not None


def test_the_edit_guard_accepts_the_lab_edit_prompt() -> None:
    assert GUARD.fullmatch(LAB_EDIT_PROMPT) is not None


@pytest.mark.parametrize("prompt", LAB_CLIP_PROMPTS)
def test_the_guard_accepts_the_three_lab_clip_prompts(prompt: str) -> None:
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
    assert graph["unet"]["inputs"]["unet_name"] == Path(LAB_MODELS["z-image-turbo-unet"][2]).name
    assert graph["clip"]["inputs"]["clip_name"] == Path(LAB_MODELS["z-image-qwen-clip"][2]).name
    assert graph["vae"]["inputs"]["vae_name"] == Path(LAB_MODELS["z-image-vae"][2]).name
    assert FLOW["params"] == {
        "width": 1344,
        "height": 768,
        "seed": 0,
        "steps": 8,
        "shift": 3,
        "cfg": 1,
        "sampler": "res_multistep",
        "scheduler": "simple",
    }
    placeholders = set(re.findall(r'"\$([a-z]+)"', json.dumps(graph)))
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


def test_the_klein_flow_fills_the_names_of_its_three_models() -> None:
    graph = FLOW_KLEIN["graph"]
    assert graph["unet"]["inputs"]["unet_name"] == Path(LAB_MODELS["flux2-klein-unet"][2]).name
    assert graph["clip"]["inputs"]["clip_name"] == Path(LAB_MODELS["flux2-qwen-clip"][2]).name
    assert graph["vae"]["inputs"]["vae_name"] == Path(LAB_MODELS["flux2-klein-vae"][2]).name
    assert FLOW_KLEIN["params"] == {
        "width": 1344,
        "height": 768,
        "seed": 0,
        "steps": 4,
        "cfg": 1,
        "sampler": "euler",
    }
    placeholders = set(re.findall(r'"\$([a-z]+)"', json.dumps(graph)))
    assert placeholders == {"prompt", "seed", "width", "height", "steps", "cfg", "sampler", "name"}


def test_the_flux3_flow_fills_the_names_of_its_three_models() -> None:
    graph = FLOW_FLUX3["graph"]
    assert graph["unet"]["inputs"]["unet_name"] == Path(LAB_MODELS["flux3-klein-unet"][2]).name
    assert graph["clip"]["inputs"]["clip_name"] == Path(LAB_MODELS["flux3-qwen3vl-clip"][2]).name
    assert graph["vae"]["inputs"]["vae_name"] == Path(LAB_MODELS["flux3-klein-vae"][2]).name
    assert FLOW_FLUX3["params"] == {
        "width": 1344,
        "height": 768,
        "seed": 0,
        "steps": 16,
        "cfg": 1,
        "sampler": "euler",
        "bbox": "",
    }
    placeholders = set(re.findall(r'"\$([a-z0-9]+)"', json.dumps(graph)))
    assert placeholders == {
        "prompt",
        "bbox",
        "seed",
        "width",
        "height",
        "steps",
        "cfg",
        "sampler",
        "name",
    }
    # The boxes join the prompt before the sampler sees it.
    assert graph["conditioning"]["inputs"]["conditioning_1"] == ["positive", 0]
    assert graph["conditioning"]["inputs"]["conditioning_2"] == ["boxes", 0]
    assert graph["sampler"]["inputs"]["positive"] == ["conditioning", 0]
    assert graph["sampler"]["inputs"]["scheduler"] == "simple"


def test_the_flux3_edit_flow_gathers_ten_references() -> None:
    graph = FLOW_FLUX3_EDIT["graph"]
    assert graph["unet"]["inputs"]["unet_name"] == Path(LAB_MODELS["flux3-klein-unet"][2]).name
    assert graph["clip"]["inputs"]["clip_name"] == Path(LAB_MODELS["flux3-qwen3vl-clip"][2]).name
    assert graph["vae"]["inputs"]["vae_name"] == Path(LAB_MODELS["flux3-klein-vae"][2]).name
    assert FLOW_FLUX3_EDIT["uploads"] == [f"image{n}" if n > 1 else "image" for n in range(1, 11)]
    assert FLOW_FLUX3_EDIT["params"]["steps"] == FLUX3_STEPS
    assert FLOW_FLUX3_EDIT["params"]["bbox"] == ""
    placeholders = set(re.findall(r'"\$([a-z0-9]+)"', json.dumps(graph)))
    assert placeholders == {
        "image",
        *(f"image{n}" for n in range(2, 11)),
        "prompt",
        "bbox",
        "seed",
        "width",
        "height",
        "steps",
        "cfg",
        "sampler",
        "name",
    }
    # Every reference loads its file; one ReferenceMultiLatent gathers the ten.
    for n in range(1, 11):
        key = "image" if n == 1 else f"image{n}"
        load = "source" if n == 1 else f"ref{n}"
        assert graph[load]["class_type"] == "LoadImage"
        assert graph[load]["inputs"]["image"] == f"${key}"
        assert graph["refs"]["inputs"][f"images.image{n}"] == [load, 0]
    assert graph["refs"]["inputs"]["positive"] == ["combined", 0]
    assert graph["refs"]["inputs"]["negative"] == ["negative", 0]
    assert graph["sampler"]["inputs"]["positive"] == ["refs", 0]
    assert graph["sampler"]["inputs"]["negative"] == ["refs", 1]
    assert graph["sampler"]["inputs"]["denoise"] == 1.0


def test_the_wan_flow_animates_the_uploaded_still() -> None:
    graph = FLOW_WAN["graph"]
    assert graph["unet"]["inputs"]["unet_name"] == Path(LAB_MODELS["wan2v2-unet"][2]).name
    assert graph["clip"]["inputs"]["clip_name"] == Path(LAB_MODELS["wan2v2-clip"][2]).name
    assert graph["vae"]["inputs"]["vae_name"] == Path(LAB_MODELS["wan2v2-vae"][2]).name
    assert graph["start"]["class_type"] == "LoadImage"
    assert graph["start"]["inputs"]["image"] == "$image"
    assert graph["latent"]["class_type"] == "Wan22ImageToVideoLatent"
    assert graph["latent"]["inputs"]["start_image"] == ["start", 0]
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
    assert (params["steps"], params["cfg"], params["shift"], params["fps"]) == (20, 5, 8, 24)
    assert (params["sampler"], params["scheduler"]) == ("uni_pc", "simple")
    assert params["negative"].strip()
    placeholders = set(re.findall(r'"\$([a-z]+)"', json.dumps(FLOW_WAN["graph"])))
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
            if input_key == "scheduler" and flow_name in PINNED_SCHEDULERS:
                assert set(values) == {PINNED_SCHEDULERS[flow_name]}, flow_name
                continue
            knob = KNOB_INPUTS[input_key]
            assert knob in knobs, (flow_name, input_key)
            # Every carrier is a placeholder, never a literal left in the flow.
            assert values == [f"${knob}"] * len(values), (flow_name, input_key, values)
        for optional in ("scheduler", "shift"):
            pinned = optional == "scheduler" and flow_name in PINNED_SCHEDULERS
            assert (optional in found) == (optional in knobs or pinned), (flow_name, optional)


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
    assert meta["name"] == "comfy"
    assert DESCRIPTION_MIN <= len(meta["description"]) <= DESCRIPTION_MAX
    headings = [
        line.removeprefix("## ").strip() for line in lines[end + 1 :] if line.startswith("## ")
    ]
    required = ["When to use", "Pieces", "Judging the result", "Pitfalls"]
    assert [heading for heading in headings if heading in required] == required
    assert "comfy.still" in text


def test_the_skill_documents_the_flows_and_the_server() -> None:
    text = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
    for flow in (
        "z-image-turbo",
        "flux3-klein",
        "flux3-klein-edit",
        "flux2-klein-4b",
        "flux2-klein-img2img",
        "wan22-i2v",
        "wan22-i2v-fast",
    ):
        assert flow in text
    assert "--disable-pinned-memory" in text
    assert "GSAP" in text
    assert "Apache-2.0" in text
    assert "GPL-3.0-or-later" in text
    # comfy_args is inert in this registry: runner.py never reads it.
    assert "comfy_args" not in text


def test_the_skill_states_the_flux3_license_cap() -> None:
    text = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
    assert "FLUX-Kommunity-NC" in text
    assert "$5M" in text
    assert "flux3-klein-unet" in text
    assert "flux2-klein-unet" in text
    # The uncapped klein stays explicitly selectable for commercial use.
    assert 'workflow: "flux2-klein-4b"' in text
    assert "uncapped" in text


EXAMPLE_FILES = (
    "examples/z-image-turbo/stills.toml",
    "examples/z-image-turbo/video-still.png",
    "examples/z-image-turbo/editorial-illustration.png",
    "examples/z-image-turbo/product-photo.png",
    "examples/z-image-turbo/watercolor.png",
    "examples/img2img.toml",
    "examples/print-iteration.png",
    "examples/README-img2img.md",
    "examples/comparison.jpg",
    "examples/flux2-klein-4b/editorial-illustration.png",
    "examples/flux2-klein-4b/watercolor.png",
    "examples/clips.toml",
    "examples/pine-fog.mp4",
    "examples/cup-steam.mp4",
    "examples/street-watercolor.mp4",
    "examples/pine-fog-fast.mp4",
    "examples/own-flow.json",
    "examples/own-flow.toml",
)


def test_the_skill_teaches_your_own_flow() -> None:
    text = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
    assert "Your own flow" in text
    assert "uploads" in text
    assert "VRAM" in text


def test_the_skill_references_and_examples_exist() -> None:
    for name in ("flows.md", "server.md", "seeds.md"):
        path = PACKAGE / "references" / name
        assert path.is_file(), name
        assert path.stat().st_size > 0, name
    for name in EXAMPLE_FILES:
        path = PACKAGE / name
        assert path.is_file(), name
        assert path.stat().st_size > 0, name


def _load_comfyclient() -> Any:
    spec = importlib.util.spec_from_file_location("comfyclient", ROOT / "lib" / "comfyclient.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


COMFYCLIENT = _load_comfyclient()

#: Each workflow enum value with the flow file that implements it.
FLOW_FOR_WORKFLOW = {
    ("still", "z-image-turbo"): "z-image-turbo.json",
    ("still", "flux3-klein"): "flux3-klein.json",
    ("still", "flux2-klein-4b"): "flux2-klein-4b.json",
    ("clip", "wan22-i2v"): "wan22-i2v.json",
    ("clip", "wan22-i2v-fast"): "wan22-i2v-fast.json",
    ("edit", "flux3-klein-edit"): "flux3-klein-edit.json",
    ("edit", "flux2-klein-img2img"): "flux2-klein-img2img.json",
}

#: The models each workflow value loads: the core gates only these, so a
#: free flow never needs another flow's licence.
FLOW_MODELS = {
    ("edit", "flux3-klein-edit"): [
        "flux3-klein-unet",
        "flux3-klein-vae",
        "flux3-qwen3vl-clip",
    ],
    ("edit", "flux2-klein-img2img"): [
        "flux2-klein-unet",
        "flux2-klein-vae",
        "flux2-qwen-clip",
    ],
    ("still", "z-image-turbo"): [
        "z-image-turbo-unet",
        "z-image-qwen-clip",
        "z-image-vae",
    ],
    ("still", "flux3-klein"): [
        "flux3-klein-unet",
        "flux3-klein-vae",
        "flux3-qwen3vl-clip",
    ],
    ("still", "flux2-klein-4b"): [
        "flux2-klein-unet",
        "flux2-klein-vae",
        "flux2-qwen-clip",
    ],
    ("clip", "wan22-i2v"): ["wan2v2-unet", "wan2v2-clip", "wan2v2-vae"],
    ("clip", "wan22-i2v-fast"): [
        "wan2v2-unet",
        "wan2v2-clip",
        "wan2v2-vae",
        "wan2v2-fastwan-lora",
    ],
}

#: Workflow values whose flows load no model needing licence acceptance.
FREE_WORKFLOWS = [
    ("still", "z-image-turbo"),
    ("still", "flux2-klein-4b"),
    ("clip", "wan22-i2v"),
    ("clip", "wan22-i2v-fast"),
    ("edit", "flux2-klein-img2img"),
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
    """Flows with no workflow mapping (edit, img2img) load only declared package files."""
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


def _package_file_names() -> set[str]:
    return {Path(model["path"]).name for model in MANIFEST["models"]}


def _flow_strings(node: object) -> set[str]:
    """Every string value in a flow document, at any depth."""
    if isinstance(node, str):
        return {node}
    if isinstance(node, dict):
        return set().union(*(_flow_strings(value) for value in node.values()), set())
    if isinstance(node, list):
        return set().union(*(_flow_strings(value) for value in node), set())
    return set()


@pytest.mark.parametrize(
    ("capability", "workflow"),
    sorted(
        (cap, wf)
        for cap in ("still", "edit", "clip")
        for wf in MANIFEST["capabilities"][cap]["flow_models"]
    ),
)
def test_each_flow_loads_exactly_the_files_its_mapping_names(
    capability: str, workflow: str
) -> None:
    """The mapping must name the files the flow loads: no more, no fewer."""
    name = FLOW_FOR_WORKFLOW[(capability, workflow)]
    flow = json.loads((PACKAGE / "flows" / name).read_text(encoding="utf-8"))
    loaded = _flow_strings(flow) & _package_file_names()
    mapped = _declared_model_files(_manifest_flow_ids(capability, workflow))
    assert loaded == mapped, name


def test_the_flux3_flow_declares_its_capped_models() -> None:
    by_id = {model["id"]: model for model in MANIFEST["models"]}
    declared = FLOW_MODELS[("still", "flux3-klein")]
    assert "flux3-klein-unet" in declared
    assert "flux3-klein-vae" in declared
    assert by_id["flux3-klein-unet"]["requires_acceptance"] is True
    assert by_id["flux3-klein-vae"]["requires_acceptance"] is True


def test_a_flow_loading_an_undeclared_restricted_model_is_caught() -> None:
    flow = json.loads((PACKAGE / "flows" / "z-image-turbo.json").read_text(encoding="utf-8"))
    assert _unlisted_loads(flow, "still", "z-image-turbo") == set()
    graph = dict(flow["graph"])
    graph["smuggled"] = {
        "class_type": "UNETLoader",
        "inputs": {"unet_name": "flux3-image-klein-int8-convrot.safetensors"},
    }
    smuggled = {"graph": graph}
    assert _unlisted_loads(smuggled, "still", "z-image-turbo") == {
        "flux3-image-klein-int8-convrot.safetensors"
    }
