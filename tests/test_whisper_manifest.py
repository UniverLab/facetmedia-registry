"""The whisper manifest's model input, model entries and machine cost.

``whisper.transcribe`` gained a ``model`` enum so a noisier recording can
run a larger Whisper model on CPU: ``small`` stays the default and
``medium``/``large-v3`` are the larger snapshots. The package declares all
three ``[[models]]`` — the capability carries a ``model`` input instead of
a ``models`` list, so the acceptance gate follows the piece's choice — and
``[requirements]`` grew to 6 GB RAM / 6 GB disk for the largest one. These
cases pin the contract as data: the enum's values and default, each model
entry verbatim, and the cost block. No model is ever downloaded.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "whisper"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
CAPABILITY = MANIFEST["capabilities"]["transcribe"]
INPUTS = CAPABILITY["inputs"]

#: The machine cost the largest model needs, mirrored so the test states it.
REQUIRED_RAM_GB = 6
REQUIRED_DISK_GB = 6

#: The three snapshots the piece's ``model`` input can name.
EXPECTED_MODELS = {
    "faster-whisper-small-transcribe": {
        "hf_repo": "Systran/faster-whisper-small",
        "revision": "536b0662742c02347bc0e980a01041f333bce120",
        "bytes": 486212372,
        "terms_url": "https://huggingface.co/Systran/faster-whisper-small",
    },
    "faster-whisper-medium-transcribe": {
        "hf_repo": "Systran/faster-whisper-medium",
        "revision": "08e178d48790749d25932bbc082711ddcfdfbc4f",
        "bytes": 1530571735,
        "terms_url": "https://huggingface.co/Systran/faster-whisper-medium",
    },
    "faster-whisper-large-v3-transcribe": {
        "hf_repo": "Systran/faster-whisper-large-v3",
        "revision": "edaa852ec7e145841d8ffdb056a99866b5f0a478",
        "bytes": 3090835702,
        "terms_url": "https://huggingface.co/Systran/faster-whisper-large-v3",
    },
}


def test_the_model_input_is_an_enum_defaulting_to_small() -> None:
    field = INPUTS["model"]
    assert field["type"] == "enum"
    assert field["values"] == ["small", "medium", "large-v3"]
    assert field["default"] == "small"
    assert "small" in field["description"]
    assert "default" in field["description"]
    assert "medium" in field["description"]
    assert "large-v3" in field["description"]


def test_the_capability_declares_no_models_list() -> None:
    """A ``model`` input picks the snapshot per piece; no fixed list."""
    assert "models" not in CAPABILITY


def test_every_model_entry_is_declared_verbatim() -> None:
    models = {str(entry["id"]): entry for entry in MANIFEST["models"]}
    assert set(models) == set(EXPECTED_MODELS)
    for model_id, expected in EXPECTED_MODELS.items():
        entry = models[model_id]
        for key, value in expected.items():
            assert entry[key] == value, f"{model_id}.{key}"
        assert entry["spdx"] == "MIT"
        assert entry["commercial_use"] is True
        assert entry["requires_acceptance"] is False


def test_the_requirements_cover_the_largest_model() -> None:
    requirements = MANIFEST["requirements"]
    assert requirements["gpu"] is False
    assert requirements["ram_gb"] == REQUIRED_RAM_GB
    assert requirements["disk_gb"] == REQUIRED_DISK_GB
    assert requirements["exclusive"] is True
    assert requirements["platforms"] == ["linux"]


def test_the_version_moved_past_the_single_model_release() -> None:
    version = tuple(int(part) for part in MANIFEST["version"].split("."))
    assert version > (0, 2, 1)
