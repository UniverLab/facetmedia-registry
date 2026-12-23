"""The senko manifest: registration, MIT license record, capability contract, and wiring."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "senko"
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
PYPROJECT: dict[str, Any] = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
README = (ROOT / "README.md").read_text(encoding="utf-8")
BOUNDARY_TOL_S = 0.15
RAM_GB = 4
DISK_GB = 2
SUMMARY_ES_MAX = 200


def test_package_metadata_and_requirements() -> None:
    assert MANIFEST["name"] == "senko"
    assert MANIFEST["version"] == "0.1.0"
    assert MANIFEST["facet"] == "voice"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["requires_facet"] == ">=0.1.0b2,<0.2"
    assert MANIFEST["uses"] == ["audiopreview"]
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert MANIFEST["requirements"] == {
        "gpu": False,
        "ram_gb": RAM_GB,
        "disk_gb": DISK_GB,
        "exclusive": False,
        "platforms": ["linux"],
    }


def test_senko_is_mit_and_no_models_are_downloaded() -> None:
    entries = {(item["subject"], item["spdx"]) for item in MANIFEST["licenses"]}
    assert ("senko", "MIT") in entries
    assert "models" not in MANIFEST


def test_diarize_capability_inputs_verify_and_preview() -> None:
    cap = MANIFEST["capabilities"]["diarize"]
    assert cap["kind"] == "text"
    assert "models" not in cap
    assert cap["verify"]["thresholds"] == {"boundary_tol_s": BOUNDARY_TOL_S}
    assert cap["preview"] == {"viewer": "generic"}
    assert 1 <= len(cap["i18n"]["es"]["summary"]) <= SUMMARY_ES_MAX
    inputs = cap["inputs"]
    assert inputs["audio"]["type"] == "path" and inputs["audio"]["required"] is True
    assert inputs["name"]["type"] == "string" and inputs["name"]["required"] is True
    assert inputs["name"]["pattern"] == "^[a-z0-9][a-z0-9-]*$"
    assert set(inputs) == {"audio", "name"}


def test_pyproject_pins_lock_and_no_overlap_docs() -> None:
    deps = set(PYPROJECT["project"]["dependencies"])
    assert deps == {
        "imageio-ffmpeg==0.6.0",
        "numpy==2.5.5",
        "pyloudnorm==0.2.0",
        "soundfile==0.13.1",
    }
    assert PYPROJECT["tool"]["uv"]["package"] is False
    assert (PACKAGE / "uv.lock").is_file()
    assert "No overlap support" in (PACKAGE / "README.md").read_text(encoding="utf-8")


def test_registry_and_docs_wiring() -> None:
    assert "senko" in [pkg["name"] for pkg in INDEX["packages"]]
    assert "| voice | senko |" in README
    assert (ROOT / "docs" / "senko.md").is_file()
    assert (PACKAGE / "examples" / "two-speaker.wav").is_file()
    assert (PACKAGE / "examples" / "diarize.toml").is_file()
