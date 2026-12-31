"""The f3d manifest: cad facet, pinned F3D 4.0.1 binary, BSD-3-Clause, no Blender.

Verifies the manifest structure, licenses (F3D under BSD-3-Clause, pillow),
BSD-3-Clause propagation through ``license_section`` and ``build_record``,
absence of any Blender/bpy dependency, the pinned Linux x86_64 tar.xz release
and its model-watch row, the single ``f3d.render`` capability with its Spanish
summary, the package uv project, and the registry index/docs entries.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

from facet_registry import facet_capability
from facetmedia.placement import license_section
from facetmedia.record import RecordSpec, build_record
from facetmedia.registry import load_registry
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "f3d"
MANIFEST: dict[str, Any] = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
PYPROJECT: dict[str, Any] = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
INDEX: dict[str, Any] = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
PINS: dict[str, Any] = tomllib.loads(
    (ROOT / "graphs" / "model-watch" / "watched-pins.toml").read_text(encoding="utf-8")
)
README = (ROOT / "README.md").read_text(encoding="utf-8")

MODEL_ID = "f3d-4.0.1-linux-x86_64"
MODEL_URL = "https://github.com/f3d-app/f3d/releases/download/v4.0.1/F3D-4.0.1-Linux-x86_64.tar.xz"
MODEL_SHA256 = "c3ed56ed9a9717b688d82d878e268b57155e1285fc38c94be424c7ae7cca6850"
MODEL_BYTES = 91400536
MODEL_PATH = "f3d/4.0.1/linux-x86_64/F3D-4.0.1-Linux-x86_64.tar.xz"
SUMMARY_LIMIT = 200
DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 720
MIN_DIM = 64
MAX_DIM = 4096
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
RAM_GB = 2
DISK_GB = 0.5
UP_VALUES = ["+Y", "+Z", "-Y", "-Z", "+X", "-X"]
BACKGROUNDS = ["solid", "transparent"]


def test_package_identity_and_no_blender_or_bpy() -> None:
    assert MANIFEST["name"] == "f3d"
    assert MANIFEST["facet"] == "cad"
    assert MANIFEST["requires_facet"] == ">=0.1.0b2,<0.2"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert MANIFEST["requirements"]["gpu"] is False
    assert MANIFEST["requirements"]["ram_gb"] == RAM_GB
    assert MANIFEST["requirements"]["disk_gb"] == DISK_GB
    assert MANIFEST["requirements"]["exclusive"] is False
    assert MANIFEST["requirements"]["platforms"] == ["linux"]
    assert "uses" not in MANIFEST

    checked_files = [PACKAGE / "package.toml", PACKAGE / "pyproject.toml"]
    checked_files.extend(sorted(PACKAGE.glob("*.py")))
    for path in checked_files:
        text = path.read_text(encoding="utf-8").lower()
        assert "blender" not in text, f"{path.name} mentions blender"
        assert "bpy" not in text, f"{path.name} mentions bpy"


def test_licenses_record_f3d_bsd3_and_pillow() -> None:
    licenses = {item["subject"]: item["spdx"] for item in MANIFEST["licenses"]}
    assert licenses == {
        "F3D": "BSD-3-Clause",
        "pillow": "MIT-CMU",
    }


def test_bsd3_clause_flows_into_license_section_and_build_record(tmp_path: Path) -> None:
    pkg = load_registry(ROOT).packages["f3d"]
    lic = license_section(pkg, pkg.models, ())
    assert {"subject": "F3D", "spdx": "BSD-3-Clause"} in lic["tools"]
    assert {"subject": "pillow", "spdx": "MIT-CMU"} in lic["tools"]
    model_lic = next(item for item in lic["models"] if item["id"] == MODEL_ID)
    assert model_lic["spdx"] == "BSD-3-Clause"
    assert model_lic["commercial_use"] is True
    assert model_lic["requires_acceptance"] is False

    out_png = tmp_path / "cube.png"
    Image.new("RGB", (MIN_DIM, MIN_DIM), color=(40, 60, 80)).save(out_png)
    spec = RecordSpec(
        name="cube",
        kind="image",
        mime="image/png",
        facet="cad",
        capability="f3d.render",
        package={
            "name": pkg.name,
            "version": pkg.version,
            "lock_sha256": pkg.lock_sha256,
        },
        tool={"name": "F3D", "version": "4.0.1"},
        models=({"id": MODEL_ID, "bytes": MODEL_BYTES, "sha256": MODEL_SHA256},),
        params={"source": "cube.stl", "name": "cube"},
        properties={"width": MIN_DIM, "height": MIN_DIM},
        registry={"commit": None, "path": str(ROOT)},
        verification={
            "status": "passed",
            "metrics": {"width": MIN_DIM, "height": MIN_DIM},
            "thresholds": {"non_bg_min": 0.002, "stddev_min": 1.0},
            "verifier": "f3d-pillow",
        },
        license=lic,
    )
    record = build_record(out_png, spec, created="2026-12-21T00:00:00Z")
    assert record["license"]["commercial_use"] is True
    assert {"subject": "F3D", "spdx": "BSD-3-Clause"} in record["license"]["tools"]
    assert record["license"]["models"][0]["spdx"] == "BSD-3-Clause"


def test_model_pin_and_watched_pins_match() -> None:
    models = {item["id"]: item for item in MANIFEST["models"]}
    assert set(models) == {MODEL_ID}
    model = models[MODEL_ID]
    assert model["spdx"] == "BSD-3-Clause"
    assert model["commercial_use"] is True
    assert model["requires_acceptance"] is False
    assert model["terms_url"] == "https://github.com/f3d-app/f3d/blob/master/LICENSE.md"
    assert model["url"] == MODEL_URL
    assert model["sha256"] == MODEL_SHA256
    assert re.fullmatch(r"[0-9a-f]{64}", model["sha256"])
    assert model["bytes"] == MODEL_BYTES
    assert model["path"] == MODEL_PATH

    pins = [pin for pin in PINS["pin"] if pin["package"] == "f3d"]
    assert len(pins) == 1
    pin = pins[0]
    assert pin["id"] == MODEL_ID
    assert pin["kind"] == "github-release"
    assert pin["repo"] == "f3d-app/f3d"
    assert pin["tag"] == "v4.0.1"
    assert pin["url"] == MODEL_URL
    assert pin["sha256"] == MODEL_SHA256
    assert pin["check"] == "https://api.github.com/repos/f3d-app/f3d/releases/latest"


def test_render_capability_shape() -> None:
    cap = MANIFEST["capabilities"]["render"]
    loaded = facet_capability("f3d.render")
    assert loaded.kind == "image"
    assert loaded.viewer == "image"
    assert cap["kind"] == "image"
    assert cap["preview"] == {"viewer": "image"}
    assert len(cap["i18n"]["es"]["summary"]) <= SUMMARY_LIMIT

    inputs = cap["inputs"]
    assert set(inputs) == {"source", "name", "width", "height", "up", "background"}
    assert inputs["source"]["type"] == "path"
    assert inputs["source"]["required"] is True
    assert inputs["name"]["type"] == "string"
    assert inputs["name"]["required"] is True
    assert NAME_RE.pattern == inputs["name"]["pattern"]
    assert inputs["width"]["type"] == "integer"
    assert inputs["width"]["default"] == DEFAULT_WIDTH
    assert inputs["width"]["min"] == MIN_DIM
    assert inputs["width"]["max"] == MAX_DIM
    assert inputs["height"]["type"] == "integer"
    assert inputs["height"]["default"] == DEFAULT_HEIGHT
    assert inputs["height"]["min"] == MIN_DIM
    assert inputs["height"]["max"] == MAX_DIM
    assert inputs["up"]["type"] == "enum"
    assert inputs["up"]["values"] == UP_VALUES
    assert inputs["up"]["default"] == "+Y"
    assert inputs["background"]["type"] == "enum"
    assert inputs["background"]["values"] == BACKGROUNDS
    assert inputs["background"]["default"] == "solid"


def test_pyproject_and_uv_lock_present() -> None:
    assert PYPROJECT["project"]["name"] == "facet-f3d"
    assert PYPROJECT["project"]["version"] == "0.1.0"
    assert PYPROJECT["project"]["requires-python"] == ">=3.12,<3.13"
    assert PYPROJECT["project"]["dependencies"] == ["pillow==13.0.0"]
    assert PYPROJECT["tool"]["uv"]["package"] is False
    assert (PACKAGE / "uv.lock").is_file()


def test_index_docs_and_root_readme_list_f3d() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "f3d" in names
    assert "| cad | f3d |" in README
    doc_text = (ROOT / "docs" / "f3d.md").read_text(encoding="utf-8")
    assert "f3d.render" in doc_text
    assert "BSD-3-Clause" in doc_text
