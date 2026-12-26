"""The bob manifest: experimental facet cad, the pinned Bob 1.3 binary and the index.

The suite reads the manifest as data: experimental in the manifest and the
index, the cad facet with the cad viewer, CPU only and Linux x86_64 only, the
one pinned bare executable with its URL, SHA-256 and size, the MIT licence
records, the inputs of the render, the example pieces, and the pieces of the
root README and cad guide that name bob.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from facetmedia.registry import load_registry

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "bob"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
CAPABILITY = MANIFEST["capabilities"]["render"]
INPUTS = CAPABILITY["inputs"]
READ = (PACKAGE / "README.md").read_text(encoding="utf-8")
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
CAD = (ROOT / "docs" / "cad.md").read_text(encoding="utf-8")
SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
PIN_SHA256 = "fa9dfb012445d6ab010b5dea0eb769cd670c84f156440b87eafbb2426641693a"
PIN_BYTES = 1253449
PIN_URL = "https://github.com/Bndrwe/bob/releases/download/v1.3/bob-linux-x86_64"
#: The manifest defaults and limits the inputs must carry.
DEFAULT_FRAMES = 24
MAX_FRAMES = 240
MAX_FPS = 60
SUMMARY_MAX = 200
HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")


def test_the_package_is_the_experimental_cad_facet_with_a_cli_runner() -> None:
    assert MANIFEST["name"] == "bob"
    assert MANIFEST["version"] == "0.2.1"
    assert MANIFEST["experimental"] is True
    assert MANIFEST["requires_facet"] == ">=0.1.0b1,<0.2"
    assert MANIFEST["facet"] == "cad"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}


def test_the_engine_is_cpu_only_and_linux_x86_64_only() -> None:
    assert MANIFEST["requirements"]["gpu"] is False
    assert "vram_gb" not in MANIFEST["requirements"]
    assert MANIFEST["requirements"]["platforms"] == ["linux"]
    assert "CPU" in READ and "Linux x86_64" in READ


def test_the_license_records_bob_as_mit() -> None:
    subjects = {item["subject"]: item["spdx"] for item in MANIFEST["licenses"]}
    assert subjects.get("Bob") == "MIT"


def test_the_single_pin_is_the_v1_3_bare_executable() -> None:
    models = {item["id"]: item for item in MANIFEST["models"]}
    assert set(models) == {"bob-linux-x86_64"}
    item = models["bob-linux-x86_64"]
    assert item["url"] == PIN_URL
    assert item["sha256"] == PIN_SHA256 and SHA256_RE.fullmatch(item["sha256"])
    assert item["bytes"] == PIN_BYTES
    assert item["spdx"] == "MIT"
    assert item["commercial_use"] is True
    assert item["requires_acceptance"] is False
    assert item["terms_url"] == "https://github.com/Bndrwe/bob/blob/main/LICENSE"
    assert item["path"].endswith("bob-1.3-linux-x86_64")


def test_the_render_is_declared_with_the_cad_viewer() -> None:
    assert CAPABILITY["kind"] == "cad"
    assert CAPABILITY["preview"] == {"viewer": "cad"}
    assert "bob" in load_registry(ROOT).packages


def test_the_inputs_are_script_name_and_the_animation_options() -> None:
    assert INPUTS["script"]["type"] == "path"
    assert INPUTS["script"]["required"] is True
    assert ".pipe" in INPUTS["script"]["description"]
    assert INPUTS["name"]["required"] is True
    assert re.compile(INPUTS["name"]["pattern"]).fullmatch("plate")
    assert not re.compile(INPUTS["name"]["pattern"]).fullmatch("Plate!")
    assert INPUTS["frames"]["default"] == DEFAULT_FRAMES and INPUTS["frames"]["min"] == 1
    assert INPUTS["frames"]["max"] == MAX_FRAMES
    assert INPUTS["fps"]["default"] == DEFAULT_FRAMES and INPUTS["fps"]["max"] == MAX_FPS
    assert INPUTS["format"]["values"] == ["gif", "y4m"]
    assert INPUTS["format"]["default"] == "gif"
    assert "pattern" in INPUTS["size"] and "default" not in INPUTS["size"]


def test_the_experimental_input_is_gone_from_the_render() -> None:
    assert "experimental" not in INPUTS


def test_the_capability_carries_a_spanish_summary() -> None:
    summary = CAPABILITY["i18n"]["es"]["summary"]
    assert isinstance(summary, str) and 0 < len(summary) <= SUMMARY_MAX


def test_the_index_lists_bob_as_experimental_after_sculta() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert names[names.index("sculta") + 1] == "bob"
    bob = next(entry for entry in INDEX["packages"] if entry["name"] == "bob")
    assert bob == {"name": "bob", "experimental": True}


def test_the_root_readme_and_cad_guide_name_bob() -> None:
    rows = [
        line
        for line in (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("| cad | bob |")
    ]
    assert len(rows) == 1
    assert "experimental" in rows[0] and "Linux x86_64" in rows[0]
    assert "## Bob renders (`bob.render`, experimental)" in CAD
    section = CAD.split("## Bob renders (`bob.render`, experimental)", 1)[1]
    assert "Bob 1.3" in section and "CPU" in section and "Linux x86_64" in section
    assert "facet pull bob" in section


def test_the_examples_are_the_plate_and_the_spin_pieces() -> None:
    plate = (PACKAGE / "examples" / "plate.pipe").read_text(encoding="utf-8")
    spin = (PACKAGE / "examples" / "spin.pipe").read_text(encoding="utf-8")
    assert "cut(cyl(0.25, 0.6, segs=48)" in plate and "render(size=(640,360), spp=16)" in plate
    assert "rot(0,0,90*t)" in spin and "render(size=(320,180), spp=8, frames=12)" in spin
    piece = tomllib.loads((PACKAGE / "examples" / "spin.toml").read_text(encoding="utf-8"))
    assert piece["capability"] == "bob.render"
    assert piece["inputs"]["script"] == "spin.pipe"
    assert not (PACKAGE / "examples" / "still.pipe").exists()
    assert not (PACKAGE / "examples" / "anim.toml").exists()


def test_the_readme_and_skill_name_the_pitfalls_and_the_pin() -> None:
    for text in (READ, SKILL):
        assert "experimental" in text
        assert "1.3" in text
        assert "several versions a day" in text
    for heading in HEADINGS:
        assert heading in SKILL
    assert "watertight" in SKILL and "edge" in SKILL
    assert "script units" in SKILL
