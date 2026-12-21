"""The lavasr manifest: registration, pins, inputs, licences and docs rows."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "lavasr"
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
README = (ROOT / "README.md").read_text(encoding="utf-8")
MODEL_ID = "lavasr-v2"
MODEL_REV = "b98dc8be472da45ab7b6346ad7997e1dfeb5911d"
MODEL_BYTES = 119844387
SOURCE_REPO = "https://github.com/ysharma3501/LavaSR.git"
SOURCE_REV = "33ac040892519c1bb4aed7eb32e79af51cc29e2a"
RAM_GB = 4
DISK_GB = 2
MIN_INPUT_SR = 8000
MAX_INPUT_SR = 48000


def _inputs() -> dict[str, Any]:
    return MANIFEST["capabilities"]["restore"]["inputs"]


def test_the_package_registers_its_name_version_facet_and_protocol() -> None:
    assert MANIFEST["name"] == "lavasr"
    assert MANIFEST["version"] == "0.1.0"
    assert MANIFEST["facet"] == "audio"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["requires_facet"] == ">=0.1.0b2,<0.2"
    assert MANIFEST["uses"] == ["audiopreview"]
    assert MANIFEST["tool_name"] == "LavaSR v2"


def test_the_engine_pins_python_env_and_upstream_source() -> None:
    assert MANIFEST["engine"] == {
        "type": "python-env",
        "python": "3.12",
        "source": {"repo": SOURCE_REPO, "rev": SOURCE_REV},
    }
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}


def test_the_requirements_are_cpu_only() -> None:
    requirements = MANIFEST["requirements"]
    assert requirements["gpu"] is False
    assert requirements["ram_gb"] == RAM_GB
    assert requirements["disk_gb"] == DISK_GB
    assert requirements["exclusive"] is False
    assert requirements["platforms"] == ["linux"]


def test_the_licences_record_apache_mit_and_runtime_deps() -> None:
    entries = {(item["subject"], item["spdx"]) for item in MANIFEST["licenses"]}
    assert ("LavaSR (repository LICENSE)", "Apache-2.0") in entries
    assert ("LavaSR (pyproject.toml classifier)", "MIT") in entries
    assert ("vocos", "MIT") in entries
    assert ("pyloudnorm", "MIT") in entries
    assert ("torch", "BSD-3-Clause") in entries
    assert ("soundfile", "BSD-3-Clause") in entries
    assert ("numpy", "BSD-3-Clause") in entries
    assert ("torchaudio", "BSD-2-Clause") in entries
    assert ("imageio-ffmpeg", "BSD-2-Clause") in entries
    assert ("librosa", "ISC") in entries
    assert ("FFmpeg (binary bundled in imageio-ffmpeg)", "GPL-3.0-or-later") in entries


def test_the_model_pin_matches_huggingface_snapshot() -> None:
    (model,) = MANIFEST["models"]
    assert model["id"] == MODEL_ID
    assert model["hf_repo"] == "YatharthS/LavaSR"
    assert model["revision"] == MODEL_REV
    assert model["bytes"] == MODEL_BYTES
    assert model["spdx"] == "Apache-2.0"
    assert model["commercial_use"] is True
    assert model["requires_acceptance"] is False


def test_the_restore_capability_inputs_and_viewer() -> None:
    capability = MANIFEST["capabilities"]["restore"]
    assert capability["kind"] == "audio"
    assert capability["models"] == [MODEL_ID]
    assert capability["preview"] == {"viewer": "audio"}
    assert "48 kHz" in capability["summary"]
    assert "48 kHz" in capability["i18n"]["es"]["summary"]
    inputs = _inputs()
    assert inputs["audio"]["type"] == "path"
    assert inputs["audio"]["required"] is True
    assert inputs["name"]["type"] == "string"
    assert inputs["name"]["required"] is True
    assert inputs["name"]["pattern"] == "^[a-z0-9][a-z0-9-]*$"
    assert inputs["input-sr"]["type"] == "integer"
    assert inputs["input-sr"]["required"] is False
    assert inputs["input-sr"]["min"] == MIN_INPUT_SR
    assert inputs["input-sr"]["max"] == MAX_INPUT_SR
    assert inputs["denoise"]["type"] == "boolean"
    assert inputs["denoise"]["default"] is True
    assert inputs["batch"]["type"] == "boolean"
    assert inputs["batch"]["default"] is False


def test_the_package_is_registered_in_index_and_root_readme() -> None:
    names = [package["name"] for package in INDEX["packages"]]
    assert "lavasr" in names
    assert "| audio | lavasr |" in README


def test_the_package_has_its_own_lockfile_and_docs() -> None:
    assert (PACKAGE / "pyproject.toml").is_file()
    assert (PACKAGE / "uv.lock").is_file()
    assert (ROOT / "docs" / "lavasr.md").is_file()
