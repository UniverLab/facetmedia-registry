"""A size that does not match the source fails before any server contact.

comfy.clip ``--width 640 --height 384`` on a 1024x576 source used to be
rejected only after the server started. The check is pure arithmetic on the
source image and the given size, so the runner's preflight raises it before
the checkout, the uploads and every submit; a matching size still starts the
server as before.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import PIL.Image
import pytest
from test_comfy_cycle import (
    _call,
    _call_failing,
    _clip_entry,
    _clone,
    _environment,
    _free_port,
    _launch,
    _model_files,
    _request,
    _stub_sdk,
    _wait_healthy,
)
from test_comfy_edit_flows import _load_runner

#: The spec's case: a 1024x576 source with a 640x384 ask.
SOURCE_SIZE = (1024, 576)
GIVEN_WIDTH = 640
GIVEN_HEIGHT = 384
#: The exact error the runner raises, wrapped as every runner failure is.
MISMATCH = "runner_failed: aspect mismatch; computed 1280x704; crop source first (e.g. with pillow)"
EDIT_MISMATCH = (
    "runner_failed: aspect mismatch; computed 1344x768; crop source first (e.g. with pillow)"
)


def _source(tmp_path: Any) -> Any:
    """The spec's 1024x576 first frame."""
    source = tmp_path / "panorama.png"
    PIL.Image.new("RGB", SOURCE_SIZE, (12, 34, 56)).save(source)
    return source


def test_a_mismatching_clip_size_fails_with_no_server_running(tmp_path: Any) -> None:
    stub_dir = _stub_sdk(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    entry = {**_clip_entry(_source(tmp_path)), "width": GIVEN_WIDTH, "height": GIVEN_HEIGHT}
    request = _request("run", out, tmp_path, {}, inputs={"image": [entry]}, capability="comfy.clip")
    done = _call_failing(stub_dir, request, tmp_path, "size-mismatch")
    assert done.returncode != 0
    assert MISMATCH in done.stderr
    assert not (tmp_path / "size-mismatch-result.json").exists()


def test_a_matching_clip_size_starts_the_server_as_before(tmp_path: Any) -> None:
    home = tmp_path / "home"
    models = _model_files(home)
    graph_file = tmp_path / "graph.json"
    upload_file = tmp_path / "upload.bin"
    stub_dir = _stub_sdk(tmp_path)
    checkout = _clone(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    entry = {**_clip_entry(_source(tmp_path)), "width": 1024, "height": 576}
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    process = _launch(checkout, graph_file, upload_file, port)
    try:
        assert _wait_healthy(f"{url}/system_stats"), "the stub ComfyUI never became healthy"
        env = _environment(stub_dir, home, url)
        request = _request(
            "run", out, tmp_path, models, inputs={"image": [entry]}, capability="comfy.clip"
        )
        result, printed = _call(stub_dir, "run", request, tmp_path, env)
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
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    module = _load_runner(monkeypatch)
    calls = _count_server_calls(monkeypatch, module)
    entry = {**_clip_entry(_source(tmp_path)), "width": GIVEN_WIDTH, "height": GIVEN_HEIGHT}
    req = SimpleNamespace(
        capability="comfy.clip",
        piece_dir=tmp_path,
        out_dir=tmp_path / "out",
        inputs={"image": [entry]},
    )
    with pytest.raises(RuntimeError) as excinfo:
        module.run(req)
    assert str(excinfo.value) == MISMATCH
    assert calls == {"upload": 0, "submit": 0}


def test_a_mismatching_edit_size_calls_neither_upload_nor_submit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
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
        capability="comfy.edit",
        piece_dir=tmp_path,
        out_dir=tmp_path / "out",
        inputs={"source": source.name, "image": [entry]},
    )
    with pytest.raises(RuntimeError) as excinfo:
        module.run(req)
    assert str(excinfo.value) == EDIT_MISMATCH
    assert calls == {"upload": 0, "submit": 0}
