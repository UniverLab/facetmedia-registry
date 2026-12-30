"""A size that does not match the source fails before any server contact.

comfy-xl.clip ``--width 640 --height 384`` on a 1024x576 source used to be
rejected only after the server started. The check is pure arithmetic on the
source image and the given size, so the runner's size entries raise it right
after the flow loads, before the checkout, the uploads and every submit; a
matching size still starts the server as before.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import PIL.Image
import pytest
import test_comfy_xl_cycle as cycle

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "comfy-xl"

#: The spec's case: a 1024x576 source with a 640x384 ask.
SOURCE_SIZE = (1024, 576)
GIVEN_WIDTH = 640
GIVEN_HEIGHT = 384
#: The exact error the runner raises, wrapped as every runner failure is.
MISMATCH = "runner_failed: aspect mismatch; computed 1280x704; crop source first (e.g. with pillow)"
EDIT_MISMATCH = (
    "runner_failed: aspect mismatch; computed 1344x768; crop source first (e.g. with pillow)"
)


def _stub_runner_sdk() -> ModuleType:
    """The runner's SDK, with a ``main`` that does nothing at import."""
    sdk = ModuleType("facet_runner_sdk")

    class Request:
        """Annotation only: the runner never builds one at import."""

    class Runner:
        def verb(self, _name: str) -> Any:
            return lambda function: function

        def main(self) -> None:
            return None

    sdk.Request = Request
    sdk.Runner = Runner
    return sdk


def _load_runner(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Import the comfy-xl runner by file path, with the stub SDK in place."""
    sys.modules.pop("size_helper", None)
    spec_lib = importlib.util.spec_from_file_location(
        "comfyclient", ROOT / "lib" / "comfyclient.py"
    )
    assert spec_lib is not None and spec_lib.loader is not None
    comfyclient = importlib.util.module_from_spec(spec_lib)
    spec_lib.loader.exec_module(comfyclient)
    facet_lib = ModuleType("facet_lib")
    facet_lib.comfyclient = comfyclient
    monkeypatch.setitem(sys.modules, "facet_runner_sdk", _stub_runner_sdk())
    monkeypatch.setitem(sys.modules, "facet_lib", facet_lib)
    monkeypatch.setitem(sys.modules, "facet_lib.comfyclient", comfyclient)
    spec = importlib.util.spec_from_file_location(
        "comfy_xl_runner_preflight", PACKAGE / "runner.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _source(tmp_path: Path) -> Path:
    """The spec's 1024x576 first frame."""
    source = tmp_path / "panorama.png"
    PIL.Image.new("RGB", SOURCE_SIZE, (12, 34, 56)).save(source)
    return source


def test_a_mismatching_clip_size_fails_with_no_server_running(tmp_path: Path) -> None:
    stub_dir = cycle._stub_sdk(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    entry = {**cycle._clip_entry(_source(tmp_path)), "width": GIVEN_WIDTH, "height": GIVEN_HEIGHT}
    request = cycle._request(
        "run", out, tmp_path, {}, inputs={"image": [entry]}, capability="comfy-xl.clip"
    )
    done = cycle._call_failing(stub_dir, request, tmp_path, "size-mismatch")
    assert done.returncode != 0
    assert MISMATCH in done.stderr
    assert not (tmp_path / "size-mismatch-result.json").exists()


def test_a_matching_clip_size_starts_the_server_as_before(tmp_path: Path) -> None:
    home, models, graph_file, stub_dir, _checkout, out, url, process = cycle._server(tmp_path)
    try:
        entry = {**cycle._clip_entry(_source(tmp_path)), "width": 1024, "height": 576}
        env = cycle._stage_environment(stub_dir, home, url, graph_file, tmp_path)
        request = cycle._request(
            "run", out, tmp_path, models, inputs={"image": [entry]}, capability="comfy-xl.clip"
        )
        result, printed = cycle._call(stub_dir, "run", request, tmp_path, env)
        assert "panorama.png uploaded as source.png" in printed
        assert result["assets"][0]["file"] == "bosque-niebla.mp4"
        assert result["assets"][0]["properties"]["width"] == SOURCE_SIZE[0]
        assert result["assets"][0]["properties"]["height"] == SOURCE_SIZE[1]
    finally:
        process.terminate()
        process.wait(timeout=10)


def _count_server_calls(monkeypatch: pytest.MonkeyPatch, module: Any) -> dict[str, int]:
    """Counters on the first server contacts; they fail the run if reached."""
    calls = {"upload": 0, "submit": 0}

    def upload(path: Any) -> str:
        calls["upload"] += 1
        raise AssertionError("upload ran before the size check")

    def submit(graph: Any) -> str:
        calls["submit"] += 1
        raise AssertionError("submit ran before the size check")

    monkeypatch.setattr(module.comfyclient, "upload", upload)
    monkeypatch.setattr(module.comfyclient, "submit", submit)
    return calls


def test_a_mismatching_clip_size_calls_neither_upload_nor_submit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    module = _load_runner(monkeypatch)
    calls = _count_server_calls(monkeypatch, module)
    entry = {**cycle._clip_entry(_source(tmp_path)), "width": GIVEN_WIDTH, "height": GIVEN_HEIGHT}
    req = SimpleNamespace(
        capability="comfy-xl.clip",
        piece_dir=tmp_path,
        out_dir=tmp_path / "out",
        inputs={"image": [entry]},
    )
    with pytest.raises(RuntimeError) as excinfo:
        module.run(req)
    assert str(excinfo.value) == MISMATCH
    assert calls == {"upload": 0, "submit": 0}


def test_a_mismatching_edit_size_calls_neither_upload_nor_submit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    module = _load_runner(monkeypatch)
    calls = _count_server_calls(monkeypatch, module)
    source = _source(tmp_path)
    entry = {
        "name": "retrato",
        "prompt": "a quiet portrait",
        "seed": 7,
        "width": GIVEN_WIDTH,
        "height": GIVEN_HEIGHT,
    }
    req = SimpleNamespace(
        capability="comfy-xl.edit",
        piece_dir=tmp_path,
        out_dir=tmp_path / "out",
        inputs={"source": source.name, "image": [entry]},
    )
    with pytest.raises(RuntimeError) as excinfo:
        module.run(req)
    assert str(excinfo.value) == EDIT_MISMATCH
    assert calls == {"upload": 0, "submit": 0}
