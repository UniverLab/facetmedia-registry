"""The bob manifest: facet cad, the MIT license and the pinned engine.

The registry suite runs without the core's pull machinery, so these checks
read the manifest as data and through ``load_registry``: facet ``cad`` with
the ``cad`` viewer, CPU only, the MIT license record like every package,
the still plus animation the runner writes, the one pinned Linux x86_64
binary with its URL and SHA-256, the experimental opt-in input with no
default, the Spanish summary every capability carries, and the index entry
that makes the package loadable.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from facet_registry import facet_capability

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "bob"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
CAPABILITY = MANIFEST["capabilities"]["render"]
INPUTS = CAPABILITY["inputs"]
READ = (PACKAGE / "README.md").read_text(encoding="utf-8")
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
#: A native engine archive is larger than a megabyte.
MIN_BINARY_BYTES = 1_000_000
#: The manifest's default frame count and animation containers.
DEFAULT_FRAMES = 24
ANIMATION_FORMATS = ["gif", "y4m"]
SUMMARY_LIMIT = 200
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200
#: The engine release the manifest's pin tracks.
ENGINE_VERSION = "0.1.0"


def test_the_package_is_the_cad_facet_with_a_cli_runner() -> None:
    assert MANIFEST["name"] == "bob"
    assert MANIFEST["facet"] == "cad"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["engine"]["type"] == "python-env"
    assert MANIFEST["engine"]["python"] == "3.12"
    assert MANIFEST["transport"]["type"] == "cli"
    assert MANIFEST["transport"]["entry"] == "runner.py"


def test_the_engine_is_cpu_only_with_no_gpu_anywhere() -> None:
    assert MANIFEST["requirements"]["gpu"] is False
    assert "vram_gb" not in MANIFEST["requirements"]
    assert MANIFEST["requirements"]["platforms"] == ["linux"]
    assert "CPU" in READ
    assert "no GPU" in SKILL or "CPU only" in SKILL


def test_the_license_records_bob_as_mit() -> None:
    subjects = {item["subject"]: item["spdx"] for item in MANIFEST["licenses"]}
    assert subjects.get("Bob") == "MIT"


def test_the_single_linux_pin_has_url_and_sha256() -> None:
    models = {item["id"]: item for item in MANIFEST["models"]}
    assert set(models) == {"bob-linux-x86_64"}
    for ident, item in models.items():
        assert item["spdx"] == "MIT", ident
        assert item["url"].startswith("https://github.com/facet/bob/"), ident
        assert ENGINE_VERSION in item["url"], ident
        assert SHA256_RE.fullmatch(item["sha256"]), ident
        assert item["bytes"] > MIN_BINARY_BYTES, ident
        assert item["path"].startswith("bob/"), ident


def test_the_render_is_declared_with_the_cad_viewer() -> None:
    assert facet_capability("bob.render").kind == "cad"
    assert CAPABILITY["kind"] == "cad"
    assert CAPABILITY["preview"] == {"viewer": "cad"}


def test_the_inputs_are_the_pipe_script_and_the_name() -> None:
    assert INPUTS["script"]["type"] == "path"
    assert INPUTS["script"]["required"] is True
    assert ".pipe" in INPUTS["script"]["description"]
    assert INPUTS["name"]["type"] == "string"
    assert INPUTS["name"]["required"] is True
    assert NAME_RE.fullmatch("still")
    assert re.compile(INPUTS["name"]["pattern"]).fullmatch("still")
    assert not re.compile(INPUTS["name"]["pattern"]).fullmatch("Still!")


def test_the_experimental_opt_in_has_no_default() -> None:
    assert INPUTS["experimental"]["type"] == "boolean"
    assert INPUTS["experimental"]["required"] is True
    assert "default" not in INPUTS["experimental"]
    assert "experimental" in INPUTS["experimental"]["description"]


def test_the_animation_inputs_are_frames_and_format() -> None:
    assert INPUTS["frames"]["type"] == "integer"
    assert INPUTS["frames"]["default"] == DEFAULT_FRAMES
    assert INPUTS["frames"]["min"] == 1
    assert INPUTS["format"]["type"] == "enum"
    assert INPUTS["format"]["values"] == ANIMATION_FORMATS
    assert INPUTS["format"]["default"] == "gif"


def test_the_capability_carries_a_spanish_summary() -> None:
    summary = CAPABILITY["i18n"]["es"]["summary"]
    assert isinstance(summary, str) and summary
    assert len(summary) <= SUMMARY_LIMIT


def test_the_index_carries_the_package() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "bob" in names
    assert (PACKAGE / "package.toml").is_file()


def test_the_root_readme_lists_bob_under_cad() -> None:
    rows = [
        line
        for line in (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("| cad | bob |")
    ]
    assert len(rows) == 1
    assert "experimental" in rows[0]
    assert "Linux x86_64" in rows[0]


def test_the_skill_validates_in_the_core_format() -> None:
    first, second, *rest = SKILL.split("---", 2)
    assert first == "" and second.strip().startswith("name:")
    frontmatter = second.strip().splitlines()
    assert "name: bob" in frontmatter
    description = next(
        line.removeprefix("description:").strip()
        for line in frontmatter
        if line.startswith("description:")
    )
    assert DESCRIPTION_MIN <= len(description) <= DESCRIPTION_MAX
    body = rest[0]
    positions = [body.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)
    assert "bob.render" in body
    assert "CPU" in body
    assert "experimental" in body
    assert "Linux x86_64" in body


def test_the_readme_names_the_engine_pin_and_the_license() -> None:
    assert ENGINE_VERSION in READ
    assert "MIT" in READ
    assert "BOB_EXE" in READ
    assert "facet pull bob" in READ
    assert "experimental" in READ
    assert "Linux x86_64" in READ


def test_the_example_is_a_pipe_script_with_a_matching_piece() -> None:
    pipe = PACKAGE / "examples" / "still.pipe"
    piece = PACKAGE / "examples" / "anim.toml"
    assert pipe.is_file() and piece.is_file()
    assert "box(" in pipe.read_text(encoding="utf-8")
    assert "cut(" in pipe.read_text(encoding="utf-8")
    example = tomllib.loads(piece.read_text(encoding="utf-8"))
    assert example["capability"] == "bob.render"
    assert example["inputs"]["script"] == "still.pipe"
    assert example["inputs"]["experimental"] is True
