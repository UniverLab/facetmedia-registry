"""The earshot manifest, skill, lock and docs: the static contract.

The runner is pure Python with its source pinned to GitHub, the MIT
licence recorded, and no GPU framework anywhere in the dependency set —
so these tests pin the manifest fields, the skill shape, the lockfile
and the docs a person reads.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "earshot"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
PYPROJECT = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
LOCK = (PACKAGE / "uv.lock").read_text(encoding="utf-8")
INDEX = (ROOT / "index.toml").read_text(encoding="utf-8")
HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
HEX40 = re.compile(r"^[0-9a-f]{40}$")
EXAMPLE = tomllib.loads((PACKAGE / "examples" / "render.toml").read_text(encoding="utf-8"))
RAM_GB = 2
DISK_GB = 1
SECONDS_MAX = 30
DEFAULT_TARGET_LUFS = -23.0


def test_manifest_identity_and_audio_facet() -> None:
    assert MANIFEST["name"] == "earshot"
    assert MANIFEST["facet"] == "audio"
    assert MANIFEST["uses"] == ["audiopreview"]
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["tool_name"] == "earshot"


def test_engine_is_cpu_only_python_env() -> None:
    assert MANIFEST["engine"]["type"] == "python-env"
    assert MANIFEST["engine"]["python"] == "3.12"
    requirements = MANIFEST["requirements"]
    assert requirements["gpu"] is False
    assert requirements["ram_gb"] == RAM_GB
    assert requirements["disk_gb"] == DISK_GB
    assert requirements["exclusive"] is False


def test_source_pinned_to_github_commit() -> None:
    source = MANIFEST["engine"]["source"]
    assert source["repo"] == "https://github.com/Leonxlnx/earshot.git"
    assert HEX40.match(source["rev"]) is not None


def test_licenses_record_mit_for_earshot() -> None:
    subjects = {entry["subject"]: entry["spdx"] for entry in MANIFEST["licenses"]}
    assert subjects["earshot"] == "MIT"
    assert subjects["numpy"] == "BSD-3-Clause"
    assert subjects["soundfile"] == "BSD-3-Clause"
    assert subjects["pyloudnorm"] == "MIT"


def test_capability_inputs_and_verify() -> None:
    capability = MANIFEST["capabilities"]["sfx"]
    assert capability["kind"] == "audio"
    inputs = capability["inputs"]
    assert inputs["description"]["required"] is True
    assert inputs["seconds"]["required"] is True
    assert inputs["seconds"]["max"] == SECONDS_MAX
    assert inputs["name"]["pattern"] == "^[a-z0-9][a-z0-9-]*$"
    assert inputs["target-lufs"]["default"] == DEFAULT_TARGET_LUFS
    assert inputs["seed"]["default"] == 0
    assert inputs["seed"]["min"] == 0
    assert capability["verify"]["thresholds"] == {"lufs_tol": 1.0, "peak_cap_dbfs": -1.0}
    assert capability["preview"] == {"viewer": "audio"}


def test_pyproject_is_stdlib_plus_audio_helpers() -> None:
    assert PYPROJECT["project"]["requires-python"] == ">=3.12,<3.13"
    assert PYPROJECT["tool"]["uv"] == {"package": False}
    assert PYPROJECT["project"]["license"] == "MIT"
    deps = "\n".join(str(dep) for dep in PYPROJECT["project"]["dependencies"])
    assert "torch" not in deps
    assert "numpy" in deps and "soundfile" in deps and "pyloudnorm" in deps


def test_lock_exists_and_pins_numpy() -> None:
    assert (PACKAGE / "uv.lock").is_file()
    assert "numpy" in LOCK


def test_skill_has_front_matter_headings_and_capability() -> None:
    assert SKILL.startswith("---\nname: earshot\n")
    positions = [SKILL.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)
    assert "earshot.sfx" in SKILL
    assert "EARSHOT_OFFLINE=1" in SKILL
    assert "seed" in SKILL


def test_skill_references_and_example_exist() -> None:
    assert (PACKAGE / "skill" / "references" / "descriptions.md").is_file()
    assert (PACKAGE / "skill" / "references" / "sources.md").is_file()
    assert (PACKAGE / "README.md").is_file()
    assert (ROOT / "docs" / "earshot.md").is_file()
    assert EXAMPLE["capability"] == "earshot.sfx"
    assert set(EXAMPLE["inputs"]) >= {"description", "name", "seconds"}


def test_index_lists_earshot() -> None:
    assert 'name = "earshot"' in INDEX
