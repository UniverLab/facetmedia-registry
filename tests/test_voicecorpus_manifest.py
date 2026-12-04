"""The voicecorpus manifest: package metadata, model pin, inputs and registration."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "voicecorpus"
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
README = (ROOT / "README.md").read_text(encoding="utf-8")

MODEL_ID = "ecapa-voxceleb"
MODEL_HF = "speechbrain/spkrec-ecapa-voxceleb"
MODEL_REV = "0f99f2d0ebe89ac095bcc5903c4dd8f72b367286"
MODEL_BYTES = 89127503
MODEL_TERMS = "https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb"
MAX_SECONDS = 30
MIN_SECONDS = 7
DEFAULT_THRESHOLD = 0.55
THRESHOLD_MIN = 0.3
THRESHOLD_MAX = 0.9
RAM_GB = 4
DISK_GB = 3


def _cap() -> dict[str, Any]:
    return MANIFEST["capabilities"]["extract"]


def test_package_identity_and_requirements() -> None:
    assert MANIFEST["name"] == "voicecorpus"
    assert MANIFEST["version"] == "0.1.0"
    assert MANIFEST["requires_facet"] == ">=0.1.0b2,<0.2"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["facet"] == "voice"
    assert MANIFEST["uses"] == ["audiopreview"]
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    req = MANIFEST["requirements"]
    assert req["gpu"] is False
    assert req["ram_gb"] == RAM_GB
    assert req["disk_gb"] == DISK_GB
    assert req["exclusive"] is True
    assert req["platforms"] == ["linux"]


def test_model_pin() -> None:
    models = {str(m["id"]): m for m in MANIFEST["models"]}
    assert set(models) == {MODEL_ID}
    m = models[MODEL_ID]
    assert m["hf_repo"] == MODEL_HF
    assert m["revision"] == MODEL_REV
    assert m["bytes"] == MODEL_BYTES
    assert m["spdx"] == "Apache-2.0"
    assert m["commercial_use"] is True
    assert m["requires_acceptance"] is False
    assert m["terms_url"] == MODEL_TERMS


def test_capability_inputs_and_contract() -> None:
    cap = _cap()
    assert cap["kind"] == "audio"
    assert cap["models"] == [MODEL_ID]
    assert cap["preview"] == {"viewer": "generic"}
    inputs = cap["inputs"]
    for key in ("audio", "transcript", "reference"):
        assert inputs[key]["type"] == "path"
        assert inputs[key]["required"] is True
    assert inputs["name"]["type"] == "string"
    assert inputs["name"]["required"] is True
    assert inputs["name"]["pattern"] == "^[a-z0-9][a-z0-9-]*$"
    threshold = inputs["threshold"]
    assert threshold["type"] == "number"
    assert threshold["default"] == DEFAULT_THRESHOLD
    assert threshold["min"] == THRESHOLD_MIN
    assert threshold["max"] == THRESHOLD_MAX
    for key, default in (("min-seconds", 7), ("max-seconds", 30)):
        field = inputs[key]
        assert field["type"] == "number"
        assert field["default"] == default
        assert field["min"] == MIN_SECONDS
        assert field["max"] == MAX_SECONDS


def test_registration_and_docs() -> None:
    names = [p["name"] for p in INDEX["packages"]]
    assert "voicecorpus" in names
    assert "| voice | voicecorpus |" in README
