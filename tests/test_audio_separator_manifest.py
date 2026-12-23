"""The audio-separator manifest: registration, 8 pinned models, licenses, and docs."""

from __future__ import annotations

import importlib.util
import sys
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "audio-separator"
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
PYPROJECT: dict[str, Any] = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
WATCHED = tomllib.loads(
    (ROOT / "graphs" / "model-watch" / "watched-pins.toml").read_text(encoding="utf-8")
)
README = (ROOT / "README.md").read_text(encoding="utf-8")

R = "https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/"
C = "https://raw.githubusercontent.com/TRvlvr/application_data/main/mdx_model_data/mdx_c_configs/"
D = "https://raw.githubusercontent.com/facebookresearch/demucs/main/demucs/remote/"
F = "https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/"
B = "model_bs_roformer_ep_317_sdr_12.9755"
M = "model_mel_band_roformer_ep_3005_sdr_11.4360"

EXPECTED_MODELS = {
    "bs-ckpt": (
        f"{R}{B}.ckpt",
        639331213,
        "5b84f37e8d444c8cb30c79d77f613a41c05868ff9c9ac6c7049c00aefae115aa",
        f"bs-ckpt/{B}.ckpt",
    ),
    "bs-yaml": (
        f"{C}{B}.yaml",
        2273,
        "2bfdd16c656bd9519aba757cc4f8834b7ede675eb1e00ec4772d74ae1c41af7f",
        f"bs-yaml/{B}.yaml",
    ),
    "mel-ckpt": (
        f"{R}{M}.ckpt",
        1007816988,
        "21b9d0958e35b8ebfbe2afe69bbd5444e5ffe2f5d80ae0d583b833d2f3c0d139",
        f"mel-ckpt/{M}.ckpt",
    ),
    "mel-yaml": (
        f"{C}{M}.yaml",
        1794,
        "d9b083b48dfdd0bd10f8a29a9c18777b0419496d938827f48a1db31bf0193aa3",
        f"mel-yaml/{M}.yaml",
    ),
    "h4-yaml": (
        f"{D}htdemucs.yaml",
        21,
        "239c445d0b14454d541ad8bd9bb271c9e536d267e8a4625208744cbb2e7bb66c",
        "h4-yaml/htdemucs.yaml",
    ),
    "h4-th": (
        f"{F}955717e8-8726e21a.th",
        84141911,
        "8726e21a993978c7ba086d3872e7608d7d5bfca646ca4aca459ffda844faa8b4",
        "h4-th/955717e8-8726e21a.th",
    ),
    "h6-yaml": (
        f"{D}htdemucs_6s.yaml",
        21,
        "207405151270af8fd81c2373c25d27950916682ac91dca7884a11ce13dad6f58",
        "h6-yaml/htdemucs_6s.yaml",
    ),
    "h6-th": (
        f"{F}5c90dfd2-34c22ccb.th",
        54996327,
        "34c22ccb381c6f9fdbf324f04e1e2fe21aaaf293f5ded163a162697ff9a02ddd",
        "h6-th/5c90dfd2-34c22ccb.th",
    ),
}
RAM_GB = 8
DISK_GB = 6
SUMMARY_ES_MAX = 200
DURATION_TOL_S = 0.25
PEAK_CEILING_DBFS = 0.0


def _load_models_module() -> Any:
    spec = importlib.util.spec_from_file_location("audio_separator_models", PACKAGE / "models.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_package_metadata_and_requirements() -> None:
    assert MANIFEST["name"] == "audio-separator"
    assert MANIFEST["version"] == "0.1.0"
    assert MANIFEST["facet"] == "audio"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["requires_facet"] == ">=0.1.0b2,<0.2"
    assert MANIFEST["uses"] == ["audiopreview"]
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert MANIFEST["requirements"] == {
        "gpu": False,
        "ram_gb": RAM_GB,
        "disk_gb": DISK_GB,
        "exclusive": True,
        "platforms": ["linux"],
    }


def test_licenses_record_mit_and_runtime_deps() -> None:
    entries = {(item["subject"], item["spdx"]) for item in MANIFEST["licenses"]}
    assert entries == {
        ("audio-separator", "MIT"),
        ("Demucs v4", "MIT"),
        ("pyloudnorm", "MIT"),
        ("PyTorch", "BSD-3-Clause"),
        ("soundfile", "BSD-3-Clause"),
        ("numpy", "BSD-3-Clause"),
        ("imageio-ffmpeg", "BSD-2-Clause"),
        ("FFmpeg", "GPL-3.0-or-later"),
    }


def test_all_eight_models_pinned_and_synced_with_models_py() -> None:
    models_mod = _load_models_module()
    by_id = {item["id"]: item for item in MANIFEST["models"]}
    assert set(by_id) == set(EXPECTED_MODELS)
    for model_id, (url, size, digest, path) in EXPECTED_MODELS.items():
        entry = by_id[model_id]
        assert entry["url"] == url
        assert entry["bytes"] == size
        assert entry["sha256"] == digest
        assert entry["path"] == path
        assert entry["spdx"] == "MIT"
        assert entry["commercial_use"] is True
        assert entry["requires_acceptance"] is False
    code_specs = {
        file_spec.model_id: (
            file_spec.filename,
            file_spec.bytes,
            file_spec.sha256,
            file_spec.license,
        )
        for spec in models_mod.MODELS.values()
        for file_spec in spec.files
    }
    assert set(code_specs) == set(EXPECTED_MODELS)
    for model_id, (_url, size, digest, path) in EXPECTED_MODELS.items():
        filename, code_size, code_hash, code_license = code_specs[model_id]
        assert filename == Path(path).name
        assert code_size == size
        assert code_hash == digest
        assert code_license == "MIT"


def test_separate_capability_inputs_thresholds_and_i18n() -> None:
    cap = MANIFEST["capabilities"]["separate"]
    assert cap["kind"] == "audio"
    assert cap["preview"] == {"viewer": "audio"}
    # Core manifest contract: a capability with a `model` input selects per piece.
    assert "models" not in cap
    assert cap["verify"]["thresholds"] == {
        "duration_tol_s": DURATION_TOL_S,
        "peak_ceiling_dbfs": PEAK_CEILING_DBFS,
    }
    es_summary = cap["i18n"]["es"]["summary"]
    assert 1 <= len(es_summary) <= SUMMARY_ES_MAX
    inputs = cap["inputs"]
    assert inputs["audio"]["type"] == "path" and inputs["audio"]["required"] is True
    assert inputs["name"]["type"] == "string" and inputs["name"]["required"] is True
    assert inputs["name"]["pattern"] == "^[a-z0-9][a-z0-9-]*$"
    assert inputs["stems"]["values"] == ["2", "4", "6"]
    assert inputs["stems"]["default"] == "2"
    assert inputs["model"]["values"] == [
        "bs-roformer",
        "mel-band-roformer",
        "htdemucs",
        "htdemucs-6s",
    ]
    assert inputs["output-format"]["values"] == ["wav", "flac"]
    assert inputs["output-format"]["default"] == "wav"


def test_pyproject_pins_and_registry_wiring() -> None:
    deps = set(PYPROJECT["project"]["dependencies"])
    assert deps == {
        "audio-separator[cpu]==0.49.1",
        "imageio-ffmpeg==0.6.0",
        "numpy==2.5.5",
        "pyloudnorm==0.2.0",
        "soundfile==0.13.1",
    }
    assert PYPROJECT["tool"]["uv"]["package"] is False
    assert (PACKAGE / "uv.lock").is_file()
    assert (ROOT / "docs" / "audio-separator.md").is_file()
    assert "audio-separator" in [pkg["name"] for pkg in INDEX["packages"]]
    assert "| audio | audio-separator |" in README
    watched_ids = {pin["id"] for pin in WATCHED["pin"] if pin["package"] == "audio-separator"}
    assert watched_ids == set(EXPECTED_MODELS)
