"""The qwen3tts manifest: the Spanish-first voice, its inputs, and its records.

The registry suite runs without the core, so the checks here read the
manifest as data: the facet is ``voice`` with the same speak contract as
kokoro, the languages are Spanish-first, the sizes name both checkpoints,
cloning carries its consent inputs, verification pins the WER threshold,
and the Apache-2.0 license of Qwen3-TTS is on record.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "qwen3tts"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
CAPABILITY = MANIFEST["capabilities"]["speak"]
INPUTS = CAPABILITY["inputs"]
CLIP_ITEMS = INPUTS["clip"]["items"]
NAME_PATTERN = re.compile(CLIP_ITEMS["name"]["pattern"])
#: The nine preset speakers the upstream CustomVoice checkpoint ships.
SPEAKERS = (
    "Serena",
    "Vivian",
    "Ryan",
    "Aiden",
    "Uncle_Fu",
    "Ono_Anna",
    "Sohee",
    "Eric",
    "Dylan",
)


def test_the_package_is_a_voice_with_the_kokoro_contract() -> None:
    assert MANIFEST["name"] == "qwen3tts"
    assert MANIFEST["facet"] == "voice"
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert CAPABILITY["kind"] == "audio"
    assert CAPABILITY["verify"]["thresholds"] == {"wer_max": 0.05}
    assert CAPABILITY["preview"] == {"viewer": "audio"}


def test_spanish_comes_first_with_both_sizes() -> None:
    assert INPUTS["language"]["type"] == "enum"
    assert INPUTS["language"]["values"] == ["es", "en"]
    assert INPUTS["language"]["default"] == "es"
    assert INPUTS["model-size"]["type"] == "enum"
    assert INPUTS["model-size"]["values"] == ["0.6B", "1.7B"]
    assert INPUTS["model-size"]["default"] == "0.6B"


def test_the_stock_voices_are_the_upstream_preset_speakers() -> None:
    assert INPUTS["voice"]["type"] == "enum"
    assert list(INPUTS["voice"]["values"]) == list(SPEAKERS)
    assert INPUTS["voice"]["default"] == "Serena"
    assert set(INPUTS["clip"]["items"]["voice"]["values"]) == set(SPEAKERS)


def test_cloning_needs_consent_and_a_transcript() -> None:
    assert INPUTS["ref-audio"]["type"] == "path"
    assert INPUTS["ref-text"]["type"] == "string"
    assert INPUTS["consent"]["type"] == "boolean"
    assert INPUTS["consent"]["default"] is False
    assert INPUTS["instruct"]["type"] == "string"
    assert INPUTS["emotion"]["values"] == [
        "neutral",
        "happy",
        "sad",
        "angry",
        "surprised",
        "fearful",
    ]
    assert INPUTS["emotion"]["default"] == "neutral"


def test_clip_items_name_their_wavs() -> None:
    assert INPUTS["clip"]["min_items"] == 1
    assert CLIP_ITEMS["name"]["required"] is True
    assert CLIP_ITEMS["text"]["required"] is True
    assert NAME_PATTERN.match("bienvenida")
    assert not NAME_PATTERN.match("Bienvenida")


def test_both_sizes_and_the_verifier_are_model_entries() -> None:
    ids = [model["id"] for model in MANIFEST["models"]]
    assert "qwen3tts-0.6b-customvoice" in ids
    assert "qwen3tts-0.6b-base" in ids
    assert "qwen3tts-1.7b-customvoice" in ids
    assert "qwen3tts-1.7b-base" in ids
    assert "faster-whisper-small-qwen3tts" in ids
    qwen = [model for model in MANIFEST["models"] if model["id"].startswith("qwen3tts-")]
    assert qwen and all(model["spdx"] == "Apache-2.0" for model in qwen)


def test_the_apache_license_is_on_record() -> None:
    subjects = [entry["subject"] for entry in MANIFEST["licenses"]]
    assert any("Qwen3-TTS" in subject for subject in subjects)
    assert any(entry["spdx"] == "Apache-2.0" for entry in MANIFEST["licenses"])


def test_the_index_lists_the_package() -> None:
    assert any(entry["name"] == "qwen3tts" for entry in INDEX["packages"])
    summary = CAPABILITY["i18n"]["es"]["summary"]
    assert isinstance(summary, str) and summary
