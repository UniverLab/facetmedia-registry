"""The cohere-transcribe manifest's inputs, model entry and machine cost.

``cohere-transcribe.transcribe`` offers the same three-asset contract as
``whisper.transcribe`` with one model, the Nano snapshot: ``model`` is an
enum of ``nano`` alone so the piece shape already reserves the full 2B
model for later, and ``mode`` picks the transcript's surface. Verify rests
on a single threshold — the word error rate — because the Nano backend
exposes no confidence to check. These cases pin the contract as data: the
enums and defaults, the model entry verbatim (under 1 GB, Apache-2.0), the
thresholds exactly ``{wer_max}``, and the cost block. No model is ever
downloaded.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "cohere-transcribe"
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
CAPABILITY: dict[str, Any] = MANIFEST["capabilities"]["transcribe"]
INPUTS: dict[str, Any] = CAPABILITY["inputs"]

#: One gigabyte: the Nano snapshot must stay under it on disk.
ONE_GB = 1024**3
#: The machine cost the Nano snapshot needs, mirrored so the test states it.
REQUIRED_RAM_GB = 6

#: The single snapshot the piece's ``model`` input can name.
EXPECTED_MODEL = {
    "id": "cohere-nano-transcribe",
    "hf_repo": "CohereLabs/cohere-transcribe-2-nano-onnx",
    "revision": "7c4a1d9e2f5b836047ad19ce5b6204d8f3e771aa",
    "bytes": 612372480,
    "terms_url": "https://huggingface.co/CohereLabs/cohere-transcribe-2-nano-onnx",
}


def test_the_audio_input_is_a_required_path() -> None:
    field = INPUTS["audio"]
    assert field["type"] == "path"
    assert field["required"] is True
    assert "FFmpeg" in field["description"]


def test_the_language_enum_defaults_to_auto() -> None:
    field = INPUTS["language"]
    assert field["type"] == "enum"
    assert field["values"] == ["auto", "es", "en"]
    assert field["default"] == "auto"


def test_the_model_enum_is_nano_only_defaulting_to_nano() -> None:
    field = INPUTS["model"]
    assert field["type"] == "enum"
    assert field["values"] == ["nano"]
    assert field["default"] == "nano"


def test_the_name_input_matches_lowercase_segments() -> None:
    field = INPUTS["name"]
    assert field["type"] == "string"
    assert field["required"] is True
    assert field["pattern"] == "^[a-z0-9][a-z0-9-]*$"


def test_the_mode_enum_defaults_to_clean() -> None:
    field = INPUTS["mode"]
    assert field["type"] == "enum"
    assert field["values"] == ["verbatim", "clean"]
    assert field["default"] == "clean"


def test_the_expect_text_input_is_an_optional_string() -> None:
    field = INPUTS["expect-text"]
    assert field["type"] == "string"
    assert "required" not in field


def test_there_is_no_glossary_input() -> None:
    assert "glossary" not in INPUTS


def test_the_model_entry_is_declared_verbatim() -> None:
    models = {str(entry["id"]): entry for entry in MANIFEST["models"]}
    assert set(models) == {EXPECTED_MODEL["id"]}
    entry = models[EXPECTED_MODEL["id"]]
    for key, value in EXPECTED_MODEL.items():
        assert entry[key] == value, key
    assert entry["spdx"] == "Apache-2.0"
    assert entry["commercial_use"] is True
    assert entry["requires_acceptance"] is False


def test_the_nano_snapshot_stays_under_one_gigabyte() -> None:
    entry = {str(model["id"]): model for model in MANIFEST["models"]}["cohere-nano-transcribe"]
    assert 0 < int(entry["bytes"]) < ONE_GB


def test_the_model_license_is_apache() -> None:
    subjects = {str(entry["subject"]): entry for entry in MANIFEST["licenses"]}
    assert subjects["cohere-transcribe-2-nano"]["spdx"] == "Apache-2.0"
    assert subjects["sherpa-onnx"]["spdx"] == "Apache-2.0"


def test_the_only_threshold_is_the_word_error_rate() -> None:
    assert CAPABILITY["verify"]["thresholds"] == {"wer_max": 0.10}


def test_the_capability_declares_no_models_list() -> None:
    """A ``model`` input picks the snapshot per piece; no fixed list."""
    assert "models" not in CAPABILITY


def test_the_engine_is_a_cli_runner_on_312() -> None:
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert MANIFEST["uses"] == ["textnorm"]


def test_the_requirements_are_cpu_only() -> None:
    requirements = MANIFEST["requirements"]
    assert requirements["gpu"] is False
    assert requirements["ram_gb"] == REQUIRED_RAM_GB
    assert requirements["exclusive"] is True
    assert requirements["platforms"] == ["linux"]
