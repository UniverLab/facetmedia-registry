"""The unlimited-svg manifest, its index entry and the vectorize schema it declares.

The registry suite runs without the core, so the input contract is
asserted as data: ``facet run`` validates pieces against these fields
before the runner sees them. The package is a CPU python-env with pinned
``transformers``, ``torch`` and Pillow, the capability is
``unlimited-svg.vectorize`` of kind image with the image viewer, and
``index.toml`` plus the root README row are the only way a package
reaches the registry.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "unlimited-svg"
RAM_GB = 8
DISK_GB = 8
SUMMARY_LIMIT = 200
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
CAPABILITY = MANIFEST["capabilities"]["vectorize"]
INPUTS = CAPABILITY["inputs"]


def test_the_package_is_a_cpu_python_env_with_unlimited_svg() -> None:
    assert MANIFEST["name"] == "unlimited-svg"
    assert MANIFEST["version"] == "0.1.0"
    assert MANIFEST["requires_facet"] == ">=0.1.0b2,<0.2"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["facet"] == "image"
    assert MANIFEST["provider"] == "Unlimited-SVG"
    assert MANIFEST["tool_name"] == "Unlimited-SVG"
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    requirements = MANIFEST["requirements"]
    assert requirements["gpu"] is False
    assert requirements["ram_gb"] == RAM_GB
    assert requirements["disk_gb"] == DISK_GB
    assert requirements["exclusive"] is False
    assert requirements["platforms"] == ["linux"]


def test_the_licences_record_mit_and_runtime_dependencies() -> None:
    licences = {entry["subject"]: entry["spdx"] for entry in MANIFEST["licenses"]}
    assert licences == {
        "Unlimited-SVG": "MIT",
        "transformers": "Apache-2.0",
        "pillow": "MIT-CMU",
        "torch": "BSD-3-Clause",
    }
    assert "models" not in MANIFEST


def test_the_pyproject_pins_transformers_torch_and_pillow() -> None:
    pyproject = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["dependencies"] == [
        "transformers==5.15.0",
        "torch==2.13.0",
        "pillow==13.0.0",
    ]
    assert pyproject["tool"]["uv"]["package"] is False
    assert (PACKAGE / "uv.lock").is_file()


def test_the_capability_is_vectorize_image_with_the_image_viewer() -> None:
    assert CAPABILITY["kind"] == "image"
    assert CAPABILITY["preview"] == {"viewer": "image"}
    assert MANIFEST["capabilities"].keys() == {"vectorize"}


def test_the_summaries_cover_english_and_spanish() -> None:
    assert CAPABILITY["summary"].startswith("Semantically vectorize")
    spanish = CAPABILITY["i18n"]["es"]["summary"]
    assert spanish.startswith("Vectoriza semánticamente")
    assert len(spanish) <= SUMMARY_LIMIT


def test_image_and_name_are_required() -> None:
    assert INPUTS["image"] == {
        "type": "path",
        "required": True,
        "description": INPUTS["image"]["description"],
    }
    assert "relative to the piece" in INPUTS["image"]["description"]
    assert INPUTS["name"]["type"] == "string"
    assert INPUTS["name"]["required"] is True
    assert INPUTS["name"]["pattern"] == "^[a-z0-9][a-z0-9-]*$"


def test_the_bundled_example_matches_the_capability() -> None:
    example = PACKAGE / "examples" / "vectorize.toml"
    assert example.is_file()
    piece = tomllib.loads(example.read_text(encoding="utf-8"))
    assert piece["capability"] == "unlimited-svg.vectorize"
    fixture = PACKAGE / "examples" / str(piece["inputs"]["image"])
    assert fixture.is_file()
    assert fixture.stat().st_size > 0


def test_the_index_carries_the_package_as_an_append() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "unlimited-svg" in names
    assert (PACKAGE / "package.toml").is_file()


def test_the_root_readme_lists_unlimited_svg_under_image() -> None:
    rows = [
        line
        for line in (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("| image | unlimited-svg |")
    ]
    assert len(rows) == 1
