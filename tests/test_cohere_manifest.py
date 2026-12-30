"""The cohere-transcribe manifest's capabilities, model entries and machine cost.

``cohere-transcribe.transcribe`` offers the same three-asset contract as
``whisper.transcribe``: the language enum (auto plus the fourteen codes), the
``model`` enum of the two Transcribe 2 models and the ``mode`` that is passed
to the model. ``cohere-transcribe.align`` times a known text: its language is
required and never ``auto``. Verify of transcripts rests on the word error
rate, the one threshold. These cases pin the contract as data: the enums and
defaults, the two model entries verbatim, the engine, and the CPU-only cost.
No model is ever downloaded.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "cohere-transcribe"
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
TRANSCRIBE: dict[str, Any] = MANIFEST["capabilities"]["transcribe"]
ALIGN: dict[str, Any] = MANIFEST["capabilities"]["align"]
TRANSCRIBE_INPUTS: dict[str, Any] = TRANSCRIBE["inputs"]
ALIGN_INPUTS: dict[str, Any] = ALIGN["inputs"]

#: The fourteen language codes both capabilities take.
LANGUAGES = ["ar", "de", "el", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh"]
#: One gigabyte, the unit the big model is measured in.
ONE_GB = 1024**3
#: The machine cost the two models need, mirrored so the test states it.
REQUIRED_RAM_GB = 12
REQUIRED_DISK_GB = 10

#: The two snapshots the piece's ``model`` input can name.
EXPECTED_MODELS = {
    "cohere-transcribe-2-nano": {
        "hf_repo": "CohereLabs/cohere-transcribe-2.0-nano",
        "revision": "d99838e261282b5198596c33d7a106ca66230ff0",
        "bytes": 915636154,
        "terms_url": "https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano",
    },
    "cohere-transcribe-2": {
        "hf_repo": "CohereLabs/cohere-transcribe-2.0",
        "revision": "e7a14c47621a0b2f905fe22e42f601ac0e218201",
        "bytes": 4298331156,
        "terms_url": "https://huggingface.co/CohereLabs/cohere-transcribe-2.0",
    },
}


def test_the_audio_input_is_a_required_path() -> None:
    for inputs in (TRANSCRIBE_INPUTS, ALIGN_INPUTS):
        field = inputs["audio"]
        assert field["type"] == "path"
        assert field["required"] is True
        assert "FFmpeg" in field["description"]


def test_the_transcribe_language_enum_is_auto_then_the_fourteen_codes() -> None:
    field = TRANSCRIBE_INPUTS["language"]
    assert field["type"] == "enum"
    assert field["values"] == ["auto", *LANGUAGES]
    assert field["default"] == "auto"


def test_the_align_language_is_required_and_never_auto() -> None:
    field = ALIGN_INPUTS["language"]
    assert field["type"] == "enum"
    assert field["values"] == LANGUAGES
    assert field["required"] is True
    assert "default" not in field


def test_the_model_enums_are_nano_and_large_defaulting_to_nano() -> None:
    for inputs in (TRANSCRIBE_INPUTS, ALIGN_INPUTS):
        field = inputs["model"]
        assert field["type"] == "enum"
        assert field["values"] == ["nano", "large"]
        assert field["default"] == "nano"


def test_the_name_input_matches_lowercase_segments() -> None:
    for inputs in (TRANSCRIBE_INPUTS, ALIGN_INPUTS):
        field = inputs["name"]
        assert field["type"] == "string"
        assert field["required"] is True
        assert field["pattern"] == "^[a-z0-9][a-z0-9-]*$"


def test_the_transcribe_mode_enum_defaults_to_clean() -> None:
    field = TRANSCRIBE_INPUTS["mode"]
    assert field["type"] == "enum"
    assert field["values"] == ["verbatim", "clean"]
    assert field["default"] == "clean"


def test_the_align_mode_enum_defaults_to_literal() -> None:
    field = ALIGN_INPUTS["mode"]
    assert field["type"] == "enum"
    assert field["values"] == ["literal", "clean"]
    assert field["default"] == "literal"


def test_the_align_text_is_a_required_string() -> None:
    field = ALIGN_INPUTS["text"]
    assert field["type"] == "string"
    assert field["required"] is True


def test_the_expect_text_input_is_an_optional_string() -> None:
    field = TRANSCRIBE_INPUTS["expect-text"]
    assert field["type"] == "string"
    assert "required" not in field


def test_there_is_no_glossary_input() -> None:
    assert "glossary" not in TRANSCRIBE_INPUTS
    assert "glossary" not in ALIGN_INPUTS


def test_the_two_model_entries_are_declared_verbatim() -> None:
    models = {str(entry["id"]): entry for entry in MANIFEST["models"]}
    assert set(models) == set(EXPECTED_MODELS)
    for model_id, expected in EXPECTED_MODELS.items():
        entry = models[model_id]
        for key, value in expected.items():
            assert entry[key] == value, (model_id, key)
        assert entry["spdx"] == "Apache-2.0"
        assert entry["commercial_use"] is True
        assert entry["requires_acceptance"] is False


def test_the_old_nano_onnx_entry_is_gone() -> None:
    ids = {str(entry["id"]) for entry in MANIFEST["models"]}
    assert "cohere-nano-transcribe" not in ids


def test_the_nano_model_is_the_small_one_and_the_large_is_bigger() -> None:
    sizes = {str(model["id"]): int(model["bytes"]) for model in MANIFEST["models"]}
    assert 0 < sizes["cohere-transcribe-2-nano"] < ONE_GB
    assert sizes["cohere-transcribe-2"] > sizes["cohere-transcribe-2-nano"]


def test_the_licenses_name_the_engine_and_drop_sherpa() -> None:
    subjects = {str(entry["subject"]): entry["spdx"] for entry in MANIFEST["licenses"]}
    assert subjects["cohere-transcribe-2-nano"] == "Apache-2.0"
    assert subjects["cohere-transcribe-2"] == "Apache-2.0"
    assert subjects["transformers"] == "Apache-2.0"
    assert subjects["torch"] == "BSD-3-Clause"
    assert subjects["torchaudio"] == "BSD-2-Clause"
    assert subjects["av"] == "BSD-3-Clause"
    assert "sherpa-onnx" not in subjects
    assert "onnxruntime" not in subjects


def test_the_only_transcribe_threshold_is_the_word_error_rate() -> None:
    assert TRANSCRIBE["verify"]["thresholds"] == {"wer_max": 0.10}


def test_the_capabilities_declare_no_models_list() -> None:
    """A ``model`` input picks the snapshot per piece; no fixed list."""
    assert "models" not in TRANSCRIBE
    assert "models" not in ALIGN


def test_the_align_capability_is_text_with_a_preview() -> None:
    assert ALIGN["kind"] == "text"
    assert ALIGN["preview"] == {"viewer": "generic"}
    assert ALIGN["i18n"]["es"]["summary"]


def test_the_engine_is_a_cli_runner_on_312() -> None:
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert MANIFEST["uses"] == ["textnorm"]
    assert MANIFEST["version"] == "0.2.2"


def test_the_engine_depends_on_transformers_and_not_on_sherpa() -> None:
    project = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    names = {
        dep.split("[")[0].split(">")[0].split("=")[0].strip()
        for dep in project["project"]["dependencies"]
    }
    assert {"transformers", "torch", "av"} <= names
    assert "sherpa-onnx" not in names
    assert "onnxruntime" not in names


def test_torch_comes_from_the_pytorch_cpu_index_only() -> None:
    uv = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["uv"]
    assert uv["sources"] == {
        "torch": {"index": "pytorch-cpu"},
        "torchaudio": {"index": "pytorch-cpu"},
    }
    assert uv["index"] == [
        {"name": "pytorch-cpu", "url": "https://download.pytorch.org/whl/cpu", "explicit": True}
    ]


def test_torch_and_torchaudio_are_pinned_at_2_11_0() -> None:
    project = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    dependencies = project["project"]["dependencies"]
    assert "torch==2.11.0" in dependencies
    assert "torchaudio==2.11.0" in dependencies


def test_the_lock_holds_torchaudio_only_as_a_cpu_build() -> None:
    lock = tomllib.loads((PACKAGE / "uv.lock").read_text(encoding="utf-8"))
    packages = {entry["name"]: entry for entry in lock["package"]}
    for name in ("torch", "torchaudio"):
        assert packages[name]["version"].endswith("+cpu")
        assert packages[name]["source"] == {"registry": "https://download.pytorch.org/whl/cpu"}
    assert not [name for name in packages if name.startswith("nvidia-")]


def test_the_requirements_are_cpu_only_with_the_large_model_budget() -> None:
    requirements = MANIFEST["requirements"]
    assert requirements["gpu"] is False
    assert requirements["ram_gb"] == REQUIRED_RAM_GB
    assert requirements["disk_gb"] == REQUIRED_DISK_GB
    assert requirements["exclusive"] is True
    assert requirements["platforms"] == ["linux"]
