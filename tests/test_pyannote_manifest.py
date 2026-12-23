"""The pyannote manifest: registration, license record, capability contract, and wiring."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from facet_registry import facet_capability

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "pyannote"
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
PYPROJECT: dict[str, Any] = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
README = (ROOT / "README.md").read_text(encoding="utf-8")
REPO = "pyannote/speaker-diarization-community-1"
BOUNDARY_TOL_S = 0.15
MIN_WORD_ATTRIBUTION = 1.0
RAM_GB = 6
DISK_GB = 4
SUMMARY_ES_MAX = 200


def test_package_metadata_and_requirements() -> None:
    assert MANIFEST["name"] == "pyannote"
    assert MANIFEST["version"] == "0.1.0"
    assert MANIFEST["facet"] == "voice"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["tool_name"] == "pyannote"
    assert MANIFEST["requires_facet"] == ">=0.1.0b2,<0.2"
    assert MANIFEST["uses"] == ["audiopreview", "snapwords"]
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert MANIFEST["requirements"] == {
        "gpu": False,
        "ram_gb": RAM_GB,
        "disk_gb": DISK_GB,
        "exclusive": True,
        "platforms": ["linux"],
    }


def test_licenses_record_mit_code_and_gated_model_terms() -> None:
    entries = {(item["subject"], item["spdx"]) for item in MANIFEST["licenses"]}
    assert ("pyannote-audio", "MIT") in entries
    assert (REPO, "CC-BY-4.0") in entries
    assert ("huggingface-hub", "Apache-2.0") in entries
    assert ("imageio-ffmpeg", "BSD-2-Clause") in entries
    assert ("numpy", "BSD-3-Clause") in entries
    assert ("soundfile", "BSD-3-Clause") in entries
    assert ("pyloudnorm", "MIT") in entries


def test_gated_model_entry_is_backend_owned() -> None:
    """Exactly the shape the core accepts for a bytes-less, gated model."""
    assert len(MANIFEST["models"]) == 1
    entry = MANIFEST["models"][0]
    assert set(entry) == {
        "id",
        "backend",
        "spdx",
        "commercial_use",
        "requires_acceptance",
        "terms_url",
        "acceptance_repos",
    }
    assert entry["id"] == "pyannote-speaker-diarization-community-1"
    assert entry["backend"] is True
    assert entry["spdx"] == "CC-BY-4.0"
    assert entry["commercial_use"] is True
    assert entry["requires_acceptance"] is True
    assert entry["terms_url"] == f"https://huggingface.co/{REPO}"
    assert entry["acceptance_repos"] == [REPO]
    for source in ("url", "sha256", "path", "hf_repo", "revision", "bytes"):
        assert source not in entry


def test_hf_token_secret_is_optional_with_settings_link() -> None:
    assert len(MANIFEST["secrets"]) == 1
    entry = MANIFEST["secrets"][0]
    assert entry["name"] == "hf-token"
    assert entry["required"] is False
    assert entry["link"] == "https://huggingface.co/settings/tokens"


def test_diarize_capability_inputs_verify_and_preview() -> None:
    cap = MANIFEST["capabilities"]["diarize"]
    assert cap["kind"] == "text"
    assert cap["preview"] == {"viewer": "generic"}
    assert 1 <= len(cap["i18n"]["es"]["summary"]) <= SUMMARY_ES_MAX
    assert cap["verify"]["thresholds"] == {
        "boundary_tol_s": BOUNDARY_TOL_S,
        "min_word_attribution": MIN_WORD_ATTRIBUTION,
    }
    inputs = cap["inputs"]
    assert set(inputs) == {"audio", "name", "transcript", "mode", "min-speakers", "max-speakers"}
    assert inputs["audio"]["type"] == "path" and inputs["audio"]["required"] is True
    assert inputs["name"]["type"] == "string" and inputs["name"]["required"] is True
    assert inputs["name"]["pattern"] == "^[a-z0-9][a-z0-9-]*$"
    assert inputs["transcript"]["type"] == "path" and inputs["transcript"]["required"] is False
    assert inputs["mode"]["type"] == "enum"
    assert inputs["mode"]["values"] == ["standard", "exclusive"]
    assert inputs["mode"]["default"] == "standard"
    for bound in ("min-speakers", "max-speakers"):
        assert inputs[bound]["type"] == "integer"
        assert inputs[bound]["required"] is False
        assert (inputs[bound]["min"], inputs[bound]["max"]) == (1, 20)


def test_pyproject_pins_and_lock_exists() -> None:
    deps = set(PYPROJECT["project"]["dependencies"])
    assert deps == {
        "huggingface-hub>=0.28",
        "imageio-ffmpeg==0.6.0",
        "numpy==2.5.5",
        "pyannote-audio>=4.0,<5",
        "pyloudnorm==0.2.0",
        "soundfile==0.13.1",
    }
    assert PYPROJECT["tool"]["uv"]["package"] is False
    assert (PACKAGE / "uv.lock").is_file()


def test_registry_and_docs_wiring() -> None:
    assert "pyannote" in [pkg["name"] for pkg in INDEX["packages"]]
    assert "| voice | pyannote |" in README
    assert (ROOT / "docs" / "pyannote.md").is_file()
    assert (PACKAGE / "examples" / "two-speaker.wav").is_file()
    assert (PACKAGE / "examples" / "diarize.toml").is_file()
    assert (PACKAGE / "examples" / "two-speaker-whisper.json").is_file()
    assert (PACKAGE / "examples" / "two-speaker-cohere.json").is_file()


def test_registry_loader_accepts_the_package_and_its_capability() -> None:
    capability = facet_capability("pyannote.diarize")
    assert capability.kind == "text"
    assert capability.package == "pyannote"
    assert capability.id == "pyannote.diarize"
