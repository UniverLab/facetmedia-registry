"""The f3d skill, package README, and bundled offline 3D fixtures.

Checks the skill front matter and section order, that it teaches ``f3d.render``
with all inputs and format thresholds, that the bundled STL and OBJ fixtures
are valid standalone geometry without network references, and that the README
documents the capability, license, binary resolution, and examples.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "f3d"
EXAMPLES = PACKAGE / "examples"
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
README = (PACKAGE / "README.md").read_text(encoding="utf-8")
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))

HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200
CUBE_VERTICES = 8
CUBE_TRIANGLES = 12


def _front_matter() -> tuple[dict[str, str], str]:
    first, second, *rest = SKILL.split("---", 2)
    assert first == "" and second.strip().startswith("name:")
    meta: dict[str, str] = {}
    for line in second.strip().splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    return meta, rest[0]


def test_skill_front_matter_and_headings_order() -> None:
    meta, body = _front_matter()
    assert meta["name"] == "f3d"
    assert DESCRIPTION_MIN <= len(meta["description"]) <= DESCRIPTION_MAX
    assert "\n" not in meta["description"]
    positions = [body.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)


def test_skill_teaches_capability_inputs_and_isolation() -> None:
    _, body = _front_matter()
    assert "f3d.render" in body
    for field in MANIFEST["capabilities"]["render"]["inputs"]:
        assert field in body, field
    assert "F3D_BIN" in body
    assert "F3D_HOME" in body
    assert "F3D_RENDERING_BACKEND" in body
    assert "BSD-3-Clause" in body
    assert "scratch" in body
    assert "--output=-" in body
    assert "0.002" in body
    assert "0.0002" in body


def test_bundled_fixtures_and_pieces_are_valid_and_offline() -> None:
    _, body = _front_matter()
    stl_text = (EXAMPLES / "cube.stl").read_text(encoding="utf-8")
    assert stl_text.startswith("solid cube")
    assert "endsolid cube" in stl_text
    assert "facet normal" in stl_text
    assert "http" not in stl_text.lower()

    obj_text = (EXAMPLES / "box.obj").read_text(encoding="utf-8")
    vertices = [line for line in obj_text.splitlines() if line.startswith("v ")]
    faces = [line for line in obj_text.splitlines() if line.startswith("f ")]
    assert len(vertices) >= CUBE_VERTICES
    assert len(faces) >= CUBE_TRIANGLES
    assert "mtllib" not in obj_text.lower()
    assert "http" not in obj_text.lower()

    for stem, source_name in (("cube", "cube.stl"), ("box", "box.obj")):
        piece = EXAMPLES / f"{stem}.toml"
        assert piece.is_file()
        assert f"examples/{stem}.toml" in body
        assert f"examples/{source_name}" in body
        data = tomllib.loads(piece.read_text(encoding="utf-8"))
        assert data["capability"] == "f3d.render"
        assert data["inputs"]["source"] == source_name
        assert (EXAMPLES / source_name).is_file()
        assert data["inputs"]["name"] == stem


def test_readme_documents_capability_license_and_examples() -> None:
    assert "f3d.render" in README
    assert "4.0.1" in README
    assert "BSD-3-Clause" in README
    assert "F3D_BIN" in README
    assert "F3D_HOME" in README
    assert "examples/cube.toml" in README
    assert "examples/box.toml" in README
