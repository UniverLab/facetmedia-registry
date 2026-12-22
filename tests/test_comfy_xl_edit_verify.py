"""The comfy-xl edit verify: identity and geometry on fixture edits.

The runner's edit verify holds an output against the reference it was
edited from: the pixel size must equal the entry's, the aspect must stay
within 5 % of the source's, and the 64x64 thumbnail identity must reach
0.6. Every case runs through ``runner.verify`` so removing the dispatch
inside ``_verify_asset`` breaks the suite.
"""

from __future__ import annotations

import contextlib
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import PIL.Image
import PIL.ImageOps

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "comfy-xl"

#: What the runner's edit verify holds every output to.
ASSERTIONS = {"min_identity": 0.6, "max_aspect_error": 0.05}
SOURCE_SIZE = (128, 96)
STRETCHED_SIZE = (96, 96)
ENTRY = {"name": "edit", "prompt": "a quiet forest", "seed": 1, "width": 128, "height": 96}

STUB_SDK = """
from pathlib import Path


class Request:
    def __init__(self, data):
        self.verb = str(data.get("verb", ""))
        self.capability = str(data.get("capability", ""))
        self.depth = str(data.get("depth", "quick"))
        self.inputs = dict(data.get("inputs") or {})
        self.out_dir = Path(str(data.get("out_dir", "")))
        self.piece_dir = Path(str(data.get("piece_dir", "")))
        self.assets = [Path(str(item)) for item in data.get("assets") or []]


class Runner:
    def __init__(self):
        self._verbs = {}

    def verb(self, name):
        def register(function):
            self._verbs[name] = function
            return function

        return register

    def main(self):
        raise SystemExit(0)
"""


def _load_runner(tmp_path: Path) -> Any:
    """The package runner as a module, without starting ComfyUI."""
    stub_dir = tmp_path / "edit-stub"
    stub_dir.mkdir()
    (stub_dir / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    facet_lib = stub_dir / "facet_lib"
    facet_lib.mkdir()
    (facet_lib / "__init__.py").write_text("", encoding="utf-8")
    (facet_lib / "comfyclient.py").write_text(
        (ROOT / "lib" / "comfyclient.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    saved_argv = sys.argv
    saved_path = list(sys.path)
    saved_modules = dict(sys.modules)
    sys.argv = [str(PACKAGE / "runner.py")]
    sys.path.insert(0, str(stub_dir))
    try:
        spec = importlib.util.spec_from_file_location("comfy_xl_edit_runner", PACKAGE / "runner.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        with contextlib.suppress(SystemExit):
            spec.loader.exec_module(module)
        return module
    finally:
        sys.argv = saved_argv
        sys.path[:] = saved_path
        for key in [key for key in sys.modules if key not in saved_modules]:
            del sys.modules[key]


def _two_tone(path: Path) -> None:
    """A source that inverts exactly: black left, white right."""
    image = PIL.Image.new("RGB", SOURCE_SIZE, (0, 0, 0))
    white = PIL.Image.new("RGB", (SOURCE_SIZE[0] // 2, SOURCE_SIZE[1]), (255, 255, 255))
    image.paste(white, (SOURCE_SIZE[0] // 2, 0))
    image.save(path)


def _verify_one(
    tmp_path: Path, source: str, output: Path, entry: dict[str, Any] = ENTRY
) -> dict[str, Any]:
    runner = _load_runner(tmp_path)
    req = SimpleNamespace(
        capability="comfy-xl.edit",
        piece_dir=tmp_path,
        inputs={"source": source, "image": [dict(entry)]},
        assets=[output],
    )
    result = runner.verify(req)
    assert len(result["assets"]) == 1
    return dict(result["assets"][0])


def test_preserved_edit_passes_with_full_identity(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    _two_tone(source)
    output = tmp_path / "edit.png"
    output.write_bytes(source.read_bytes())
    verdict = _verify_one(tmp_path, source.name, output)
    assert verdict["passed"] is True
    assert verdict["metrics"]["identity"] >= ASSERTIONS["min_identity"]
    assert verdict["metrics"]["aspect_error"] <= ASSERTIONS["max_aspect_error"]
    assert verdict["thresholds"] == {
        "width": SOURCE_SIZE[0],
        "height": SOURCE_SIZE[1],
        "max_aspect_error": ASSERTIONS["max_aspect_error"],
        "min_identity": ASSERTIONS["min_identity"],
    }
    assert verdict["verifier"] == "pillow"


def test_inverted_edit_fails_on_identity(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    _two_tone(source)
    output = tmp_path / "edit.png"
    with PIL.Image.open(source) as image:
        PIL.ImageOps.invert(image.convert("RGB")).save(output)
    verdict = _verify_one(tmp_path, source.name, output)
    assert verdict["passed"] is False
    assert verdict["metrics"]["identity"] < ASSERTIONS["min_identity"]


def test_stretched_edit_fails_on_aspect_error(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    _two_tone(source)
    output = tmp_path / "edit.png"
    with PIL.Image.open(source) as image:
        image.resize(STRETCHED_SIZE).save(output)
    entry = {**ENTRY, "width": STRETCHED_SIZE[0], "height": STRETCHED_SIZE[1]}
    verdict = _verify_one(tmp_path, source.name, output, entry)
    assert verdict["passed"] is False
    assert verdict["metrics"]["width"] == STRETCHED_SIZE[0]
    assert verdict["metrics"]["height"] == STRETCHED_SIZE[1]
    assert verdict["metrics"]["identity"] >= ASSERTIONS["min_identity"]
    assert verdict["metrics"]["aspect_error"] > ASSERTIONS["max_aspect_error"]


def test_wrong_size_edit_fails_even_with_matching_aspect_and_identity(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    _two_tone(source)
    output = tmp_path / "edit.png"
    with PIL.Image.open(source) as image:
        image.resize((64, 48)).save(output)
    verdict = _verify_one(tmp_path, source.name, output)
    assert verdict["passed"] is False
    assert verdict["metrics"]["aspect_error"] == 0.0
    assert verdict["metrics"]["identity"] >= ASSERTIONS["min_identity"]


def test_missing_source_falls_back_to_size(tmp_path: Path) -> None:
    output = tmp_path / "edit.png"
    PIL.Image.new("RGB", SOURCE_SIZE, (40, 90, 140)).save(output)
    verdict = _verify_one(tmp_path, "gone.png", output)
    assert verdict["passed"] is True
    assert verdict["metrics"] == {"width": SOURCE_SIZE[0], "height": SOURCE_SIZE[1]}
    assert verdict["thresholds"] == {"width": SOURCE_SIZE[0], "height": SOURCE_SIZE[1]}


def test_corrupt_output_fails_with_an_error(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    _two_tone(source)
    output = tmp_path / "edit.png"
    output.write_bytes(b"not a png at all")
    verdict = _verify_one(tmp_path, source.name, output)
    assert verdict["passed"] is False
    assert "error" in verdict["metrics"]
    assert verdict["thresholds"] == {
        "width": SOURCE_SIZE[0],
        "height": SOURCE_SIZE[1],
        "max_aspect_error": ASSERTIONS["max_aspect_error"],
        "min_identity": ASSERTIONS["min_identity"],
    }
