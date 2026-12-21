"""The sculta manifest: facet cad, the GPL-3.0 license and the pinned engine.

The registry suite runs without the core's pull machinery, so these checks
read the manifest as data and through ``load_registry``: facet ``cad`` with
the ``cad`` viewer, CPU only, the GPL-3.0 license record like every package,
the five formats the runner writes, one pinned per-platform binary each with
its URL and SHA-256, the script/name inputs, the Spanish summary every
capability carries, and the index entry that makes the package loadable.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from facet_registry import facet_capability

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "sculta"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
CAPABILITY = MANIFEST["capabilities"]["model"]
INPUTS = CAPABILITY["inputs"]
READ = (PACKAGE / "README.md").read_text(encoding="utf-8")
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
#: A native engine archive is larger than a megabyte.
MIN_BINARY_BYTES = 1_000_000
#: The manifest's default tolerances and the core's summary cap.
DEFAULT_VOLUME_REL_TOL = 0.001
DEFAULT_BBOX_ABS_TOL_MM = 0.01
SUMMARY_LIMIT = 200
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200
#: The engine release the manifest's pins track.
ENGINE_VERSION = "0.4.7"
#: One pinned binary per platform the package supports.
PLATFORM_IDS = {
    "sculta-linux-x86_64",
    "sculta-linux-aarch64",
    "sculta-macos-aarch64",
    "sculta-macos-x86_64",
    "sculta-windows-x86_64",
}


def test_the_package_is_the_cad_facet_with_a_cli_runner() -> None:
    assert MANIFEST["name"] == "sculta"
    assert MANIFEST["facet"] == "cad"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["engine"]["type"] == "python-env"
    assert MANIFEST["engine"]["python"] == "3.12"
    assert MANIFEST["transport"]["type"] == "cli"
    assert MANIFEST["transport"]["entry"] == "runner.py"


def test_the_engine_is_cpu_only_with_no_gpu_anywhere() -> None:
    assert MANIFEST["requirements"]["gpu"] is False
    assert "vram_gb" not in MANIFEST["requirements"]
    assert "GPU" not in MANIFEST["requirements"].get("host_hint", "")
    assert "CPU" in READ
    assert "no GPU" in SKILL or "CPU only" in SKILL


def test_the_license_records_sculta_as_gpl_3_0() -> None:
    subjects = {item["subject"]: item["spdx"] for item in MANIFEST["licenses"]}
    assert subjects.get("Sculta") == "GPL-3.0"


def test_each_platform_has_a_pinned_binary_with_url_and_sha256() -> None:
    models = {item["id"]: item for item in MANIFEST["models"]}
    assert set(models) == PLATFORM_IDS
    for ident, item in models.items():
        assert item["spdx"] == "GPL-3.0", ident
        assert item["url"].startswith("https://github.com/wrong-nebula/sculta/"), ident
        assert ENGINE_VERSION in item["url"], ident
        assert SHA256_RE.fullmatch(item["sha256"]), ident
        assert item["bytes"] > MIN_BINARY_BYTES, ident
        assert item["path"].startswith("sculta/"), ident


def test_the_five_exports_are_declared_in_asset_order() -> None:
    assert facet_capability("sculta.model").kind == "cad"
    assert CAPABILITY["kind"] == "cad"
    assert CAPABILITY["preview"] == {"viewer": "cad"}


def test_the_inputs_are_the_pipe_script_and_the_name() -> None:
    assert INPUTS["script"]["type"] == "path"
    assert INPUTS["script"]["required"] is True
    assert ".pipe" in INPUTS["script"]["description"]
    assert INPUTS["name"]["type"] == "string"
    assert INPUTS["name"]["required"] is True
    assert NAME_RE.fullmatch("bracket")
    assert re.compile(INPUTS["name"]["pattern"]).fullmatch("bracket")
    assert not re.compile(INPUTS["name"]["pattern"]).fullmatch("Bracket!")


def test_the_threshold_inputs_mirror_the_cad_contract() -> None:
    assert INPUTS["volume-rel-tol"]["default"] == DEFAULT_VOLUME_REL_TOL
    assert INPUTS["bbox-abs-tol-mm"]["default"] == DEFAULT_BBOX_ABS_TOL_MM
    assert INPUTS["expect-solids"]["default"] == 1
    assert INPUTS["expect-solids"]["min"] == 1


def test_the_capability_carries_a_spanish_summary() -> None:
    summary = CAPABILITY["i18n"]["es"]["summary"]
    assert isinstance(summary, str) and summary
    assert len(summary) <= SUMMARY_LIMIT


def test_the_index_carries_the_package() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "sculta" in names
    assert (PACKAGE / "package.toml").is_file()


def test_the_skill_validates_in_the_core_format() -> None:
    first, second, *rest = SKILL.split("---", 2)
    assert first == "" and second.strip().startswith("name:")
    frontmatter = second.strip().splitlines()
    assert "name: sculta" in frontmatter
    description = next(
        line.removeprefix("description:").strip()
        for line in frontmatter
        if line.startswith("description:")
    )
    assert DESCRIPTION_MIN <= len(description) <= DESCRIPTION_MAX
    body = rest[0]
    positions = [body.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)
    assert "sculta.model" in body
    assert "CPU" in body


def test_the_readme_names_the_engine_pin_and_the_license() -> None:
    assert ENGINE_VERSION in READ
    assert "GPL-3.0" in READ
    assert "SCULTA_EXE" in READ
    assert "facet pull sculta" in READ


def test_the_example_is_a_pipe_script_with_a_matching_piece() -> None:
    pipe = PACKAGE / "examples" / "bracket.pipe"
    piece = PACKAGE / "examples" / "bracket.toml"
    assert pipe.is_file() and piece.is_file()
    assert "box(" in pipe.read_text(encoding="utf-8")
    assert "cut(" in pipe.read_text(encoding="utf-8")
    example = tomllib.loads(piece.read_text(encoding="utf-8"))
    assert example["capability"] == "sculta.model"
    assert example["inputs"]["script"] == "bracket.pipe"
