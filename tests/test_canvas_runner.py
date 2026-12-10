"""The canvas runner against a stub SDK, stdlib only at run time.

The runner is a subprocess of the host ``python`` with a stub
``facet_runner_sdk`` on ``PYTHONPATH`` (the pull-time surface, mirroring
the new core: ``announce_url`` refuses non-https, so the review falls
back to the same marker direct). These cases prove the run dispatch, the
announced address, the save-and-done drive, the marks conversion, the
verify and preview verdicts and both doctor depths without a person.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from http import HTTPStatus
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "canvas"
RUNNER = PACKAGE / "runner.py"
MARKER = "\x1ffacet-open\x1f"
#: The last round of the example review fixture.
LAST_ROUND = 2
PNG = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADU"
    "lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)

#: The pull-time SDK surface the runner touches; the real one is copied in.
STUB_SDK = """
import json
import sys
from pathlib import Path

ANNOUNCE_MARKER = "\\x1ffacet-open\\x1f"


def announce_url(url):
    if not url.startswith("https://"):
        raise ValueError("announce_url needs an https:// address")


class SecretNotSet(KeyError):
    pass


class Request:
    def __init__(self, data):
        self.verb = str(data.get("verb", ""))
        self.capability = str(data.get("capability", ""))
        self.depth = str(data.get("depth", "quick"))
        self.inputs = dict(data.get("inputs") or {})
        self.out_dir = Path(str(data.get("out_dir", "")))
        self.piece_dir = Path(str(data.get("piece_dir", "")))
        self.assets = [Path(str(item)) for item in data.get("assets") or []]

    @classmethod
    def from_file(cls, path):
        return cls(json.loads(Path(path).read_text()))


class Runner:
    def __init__(self):
        self._verbs = {}

    def verb(self, name):
        def register(function):
            self._verbs[name] = function
            return function

        return register

    def run(self, argv):
        verb, *rest = argv
        values = {rest[index]: rest[index + 1] for index in range(0, len(rest), 2)}
        try:
            result = self._verbs[verb](Request.from_file(values["--input"]))
        except ValueError as exc:
            print(f"error: {exc.args[0] if exc.args else exc}", file=sys.stderr)
            return 1
        Path(values["--result"]).write_text(json.dumps(result))
        return 0

    def main(self):
        raise SystemExit(self.run(sys.argv[1:]))
"""


def _stub_dir(tmp_path: Path) -> Path:
    """A directory holding the stub SDK, for PYTHONPATH."""
    folder = tmp_path / "stub-modules"
    folder.mkdir(exist_ok=True)
    (folder / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    return folder


def _environment(stub_dir: Path) -> dict[str, str]:
    """The subprocess environment: stub SDK first on the path."""
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join([str(stub_dir), environment.get("PYTHONPATH", "")])
    return environment


def _request(
    verb: str,
    capability: str,
    out_dir: Path,
    piece_dir: Path,
    inputs: dict[str, Any],
    assets: tuple[Path, ...] = (),
    depth: str = "quick",
) -> dict[str, Any]:
    return {
        "protocol": 1,
        "verb": verb,
        "capability": capability,
        "depth": depth,
        "inputs": inputs,
        "out_dir": str(out_dir),
        "piece_dir": str(piece_dir),
        "models": {},
        "assets": [str(path) for path in assets],
    }


def _piece(tmp_path: Path) -> Path:
    """A piece dir with the example image, scene and review beside it."""
    piece = tmp_path / "piece"
    piece.mkdir(exist_ok=True)
    shutil.copy(PACKAGE / "examples" / "sample.svg", piece / "sample.svg")
    shutil.copy(PACKAGE / "examples" / "sample.review.json", piece / "sample.review.json")
    shutil.copy(PACKAGE / "examples" / "sample.excalidraw", piece / "sample.excalidraw")
    return piece


def _free_port() -> int:
    """A port the kernel has just called free on the loopback interface."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _call(
    stub_dir: Path,
    verb: str,
    request: dict[str, Any],
    out_dir: Path,
) -> subprocess.CompletedProcess[str]:
    """Run one verb to completion; the result file holds the answer."""
    input_path = out_dir / "request.json"
    result_path = out_dir / "result.json"
    input_path.write_text(json.dumps(request), encoding="utf-8")
    return subprocess.run(
        [
            sys.executable,
            str(RUNNER),
            verb,
            "--input",
            str(input_path),
            "--result",
            str(result_path),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=_environment(stub_dir),
        cwd=out_dir,
    )


def _result(out_dir: Path) -> dict[str, Any]:
    return json.loads((out_dir / "result.json").read_text(encoding="utf-8"))


def test_marks_run_writes_the_marks_file(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    done = _call(
        stub,
        "run",
        _request(
            "run",
            "canvas.marks",
            out,
            piece,
            {
                "review": str(piece / "sample.review.json"),
                "round": 1,
                "name": "sample",
            },
        ),
        out,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assets = _result(out)["assets"]
    assert [asset["file"] for asset in assets] == ["sample.marks.json"]
    body = json.loads((out / "sample.marks.json").read_text(encoding="utf-8"))
    assert body["round"] == 1 and body["unit"] == "px"
    assert [(mark["id"], mark["kind"], mark["author"]) for mark in body["marks"]] == [
        ("k1a2b3c4", "arrow", "person"),
        ("ag-note-1", "text", "agent"),
    ]


def test_marks_run_defaults_to_the_last_round(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    done = _call(
        stub,
        "run",
        _request(
            "run",
            "canvas.marks",
            out,
            piece,
            {
                "review": str(piece / "sample.review.json"),
                "name": "sample",
            },
        ),
        out,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    body = json.loads((out / "sample.marks.json").read_text(encoding="utf-8"))
    assert body["round"] == LAST_ROUND
    assert [mark["kind"] for mark in body["marks"]] == ["stroke", "shape"]


def test_run_refuses_a_dead_scale_and_origin(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    base = {"image": str(piece / "sample.svg"), "name": "sample"}
    bad_scale = _call(
        stub,
        "run",
        _request("run", "canvas.review", out, piece, {**base, "scale": 0}),
        out,
    )
    assert bad_scale.returncode != 0
    assert "scale" in bad_scale.stderr
    bad_origin = _call(
        stub,
        "run",
        _request("run", "canvas.review", out, piece, {**base, "origin": [0]}),
        out,
    )
    assert bad_origin.returncode != 0
    assert "origin" in bad_origin.stderr


def _announced_url(process: subprocess.Popen[str]) -> str:
    """The session address the review prints through the announce marker."""
    assert process.stdout is not None
    line = process.stdout.readline()
    assert line.startswith(MARKER), line
    return line[len(MARKER) :].strip()


def _wait_healthy(url: str) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url + "/health", timeout=2) as response:
                if response.status == HTTPStatus.OK:
                    return
        except OSError:
            time.sleep(0.2)
    raise AssertionError(f"{url} never turned healthy")


def _post(url: str, path: str, token: str, payload: dict[str, Any]) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url + path,
        data=body,
        headers={"Content-Type": "application/json", "X-Facet-Token": token},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


def test_review_run_announces_serves_and_finishes(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    input_path = out / "request.json"
    result_path = out / "result.json"
    input_path.write_text(
        json.dumps(
            _request(
                "run",
                "canvas.review",
                out,
                piece,
                {
                    "image": str(piece / "sample.svg"),
                    "name": "sample",
                },
            )
        ),
        encoding="utf-8",
    )
    process = subprocess.Popen(
        [
            sys.executable,
            str(RUNNER),
            "run",
            "--input",
            str(input_path),
            "--result",
            str(result_path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=_environment(stub),
        cwd=out,
    )
    try:
        announced = _announced_url(process)
        assert announced.startswith("http://127.0.0.1:")
        base, _, query = announced.partition("?")
        assert query.startswith("token=")
        token = query[len("token=") :]
        _wait_healthy(base)
        assert _post(base, "/save", token, {"elements": [], "png": PNG}) == {"round": 1}
        assert _post(base, "/done", token, {}) == {"done": True}
        assert process.wait(timeout=60) == 0
    finally:
        if process.poll() is None:
            process.kill()
    assets = [asset["file"] for asset in _result(out)["assets"]]
    assert assets == ["sample.review.json", "sample-1.png"]
    assert (out / "sample.review.json").is_file()


def test_review_run_refuses_without_inputs(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    done = _call(
        stub,
        "run",
        _request("run", "canvas.review", out, piece, {"name": "sample"}),
        out,
    )
    assert done.returncode != 0
    assert "an image, a scene, or both" in done.stderr


def test_review_run_refuses_bad_scenes(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    base = {"name": "sample"}
    missing = _call(
        stub,
        "run",
        _request(
            "run",
            "canvas.review",
            out,
            piece,
            {**base, "scene": str(piece / "gone.excalidraw")},
        ),
        out,
    )
    assert missing.returncode != 0
    assert "no such scene" in missing.stderr
    odd = piece / "scene.txt"
    odd.write_text("{}", encoding="utf-8")
    suffix = _call(
        stub,
        "run",
        _request("run", "canvas.review", out, piece, {**base, "scene": str(odd)}),
        out,
    )
    assert suffix.returncode != 0
    assert ".excalidraw or .json" in suffix.stderr
    bare = piece / "bare.excalidraw"
    bare.write_text("{}", encoding="utf-8")
    empty = _call(
        stub,
        "run",
        _request("run", "canvas.review", out, piece, {**base, "scene": str(bare)}),
        out,
    )
    assert empty.returncode != 0
    assert "no elements list" in empty.stderr


def _drive_review(stub: Path, out: Path, inputs: dict[str, Any]) -> dict[str, Any]:
    """Serve one review to ``Done`` through the runner, saving a round."""
    input_path = out / "request.json"
    result_path = out / "result.json"
    piece = Path(inputs.get("image") or inputs.get("scene") or out).parent
    input_path.write_text(
        json.dumps(_request("run", "canvas.review", out, piece, inputs)),
        encoding="utf-8",
    )
    process = subprocess.Popen(
        [
            sys.executable,
            str(RUNNER),
            "run",
            "--input",
            str(input_path),
            "--result",
            str(result_path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=_environment(stub),
        cwd=out,
    )
    try:
        announced = _announced_url(process)
        base, _, query = announced.partition("?")
        assert query.startswith("token=")
        token = query[len("token=") :]
        _wait_healthy(base)
        assert _post(base, "/save", token, {"elements": [], "png": PNG}) == {"round": 1}
        assert _post(base, "/done", token, {}) == {"done": True}
        assert process.wait(timeout=60) == 0
    finally:
        if process.poll() is None:
            process.kill()
    return _result(out)


def test_scene_only_review_run_verifies_cleanly(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    scene = str(piece / "sample.excalidraw")
    result = _drive_review(stub, out, {"scene": scene, "name": "sample"})
    assert [asset["file"] for asset in result["assets"]] == [
        "sample.review.json",
        "sample-1.png",
    ]
    assert result["assets"][0]["inputs"] == [scene]
    assert result["assets"][0]["params"]["scene"] == scene
    assert "image" not in result["assets"][0]["params"]
    body = json.loads((out / "sample.review.json").read_text(encoding="utf-8"))
    assert body["image"] is None
    assert body["scene"] == "sample.excalidraw"
    done = _call(
        stub,
        "verify",
        _request(
            "verify",
            "canvas.review",
            out,
            piece,
            {},
            assets=(out / "sample.review.json",),
        ),
        out,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    verdicts = {asset["file"]: asset for asset in _result(out)["assets"]}
    assert verdicts["sample.review.json"]["passed"] is True
    metrics = verdicts["sample.review.json"]["metrics"]
    assert metrics == {
        "rounds": 1,
        "image": None,
        "last_round": 1,
        "scene": "sample.excalidraw",
    }
    done = _call(
        stub,
        "preview",
        _request(
            "preview",
            "canvas.review",
            out,
            piece,
            {},
            assets=(out / "sample.review.json",),
        ),
        out,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    preview_file = out / "sample.review.json.preview.json"
    assert preview_file.is_file()
    preview_doc = json.loads(preview_file.read_text(encoding="utf-8"))
    assert preview_doc["fields"] == {
        "image": None,
        "scene": "sample.excalidraw",
        "rounds": 1,
        "last_round": 1,
        "unit": "px",
    }
    assert "sample.excalidraw" in preview_doc["summary"]


def test_image_and_scene_review_run_lists_both_inputs(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    result = _drive_review(
        stub,
        out,
        {
            "image": str(piece / "sample.svg"),
            "scene": str(piece / "sample.excalidraw"),
            "name": "sample",
        },
    )
    assert [asset["file"] for asset in result["assets"]] == [
        "sample.review.json",
        "sample-1.png",
    ]
    assert result["assets"][0]["inputs"] == [
        str(piece / "sample.svg"),
        str(piece / "sample.excalidraw"),
    ]
    body = json.loads((out / "sample.review.json").read_text(encoding="utf-8"))
    assert body["image"] == "sample.svg"
    assert body["scene"] == "sample.excalidraw"


def test_marks_reads_a_scene_only_review_round(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    review_path = piece / "scene.review.json"
    review_path.write_text(
        json.dumps(
            {
                "image": None,
                "scene": "sample.excalidraw",
                "rounds": [
                    {
                        "round": 1,
                        "saved_at": "2026-12-04T07:00:00Z",
                        "unit": "px",
                        "scale": 1,
                        "origin": [0, 0],
                        "elements": [
                            {"id": "ag-box-1", "type": "rectangle", "x": 1, "y": 2},
                            {"id": "k1a2b3c4", "type": "text", "x": 3, "y": 4},
                        ],
                        "png": "scene-1.png",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    done = _call(
        stub,
        "run",
        _request(
            "run",
            "canvas.marks",
            out,
            piece,
            {"review": str(review_path), "name": "scene"},
        ),
        out,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    body = json.loads((out / "scene.marks.json").read_text(encoding="utf-8"))
    assert [(mark["id"], mark["author"]) for mark in body["marks"]] == [
        ("ag-box-1", "agent"),
        ("k1a2b3c4", "person"),
    ]


def test_serve_writes_beside_the_asset(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    asset = piece / "sample.svg"
    out = tmp_path / "out"
    out.mkdir()
    port = _free_port()
    token = "gallery-token"
    input_path = out / "request.json"
    result_path = out / "result.json"
    input_path.write_text(
        json.dumps(
            _request(
                "serve",
                "canvas.review",
                out,
                piece,
                {
                    "asset": str(asset),
                    "port": port,
                    "token": token,
                },
            )
        ),
        encoding="utf-8",
    )
    process = subprocess.Popen(
        [
            sys.executable,
            str(RUNNER),
            "serve",
            "--input",
            str(input_path),
            "--result",
            str(result_path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=_environment(stub),
        cwd=out,
    )
    try:
        _wait_healthy(f"http://127.0.0.1:{port}")
        assert _post(f"http://127.0.0.1:{port}", "/save", token, {"elements": [], "png": PNG}) == {
            "round": 1
        }
        assert _post(f"http://127.0.0.1:{port}", "/done", token, {}) == {"done": True}
        assert process.wait(timeout=60) == 0
    finally:
        if process.poll() is None:
            process.kill()
    assert (piece / "sample.review.json").is_file()
    assert (piece / "sample-1.png").is_file()


def test_verify_and_preview_judge_the_assets(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    review = piece / "sample.review.json"
    raw = base64.b64decode(PNG.split(",", 1)[1])
    (piece / "sample-1.png").write_bytes(raw)
    (piece / "sample-2.png").write_bytes(raw)
    done = _call(
        stub,
        "verify",
        _request("verify", "canvas.review", out, piece, {}, assets=(review,)),
        out,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    verdicts = {asset["file"]: asset for asset in _result(out)["assets"]}
    assert verdicts["sample.review.json"]["passed"] is True
    assert verdicts["sample.review.json"]["metrics"]["rounds"] == LAST_ROUND
    done = _call(
        stub,
        "preview",
        _request("preview", "canvas.review", out, piece, {}, assets=(review,)),
        out,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    entry = _result(out)["assets"][0]
    assert (out / entry["preview"]).is_file()


def test_verify_passes_with_zero_saved_rounds(tmp_path: Path) -> None:
    """Pressing Done with nothing drawn leaves rounds empty and still passes."""
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    empty = piece / "empty.review.json"
    empty.write_text(json.dumps({"image": "sample.svg", "rounds": []}), encoding="utf-8")
    empty_scene = piece / "empty-scene.review.json"
    empty_scene.write_text(
        json.dumps({"image": None, "scene": "sample.excalidraw", "rounds": []}),
        encoding="utf-8",
    )
    neither = piece / "neither.review.json"
    neither.write_text(json.dumps({"image": None, "rounds": []}), encoding="utf-8")
    done = _call(
        stub,
        "verify",
        _request("verify", "canvas.review", out, piece, {}, assets=(empty, empty_scene, neither)),
        out,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    verdicts = {asset["file"]: asset for asset in _result(out)["assets"]}
    assert verdicts["empty.review.json"]["passed"] is True
    assert verdicts["empty.review.json"]["metrics"] == {
        "rounds": 0,
        "image": "sample.svg",
        "last_round": None,
    }
    assert verdicts["empty-scene.review.json"]["passed"] is True
    assert verdicts["empty-scene.review.json"]["metrics"] == {
        "rounds": 0,
        "image": None,
        "last_round": None,
        "scene": "sample.excalidraw",
    }
    assert verdicts["neither.review.json"]["passed"] is False
    assert "no image or scene" in verdicts["neither.review.json"]["metrics"]["error"]


def test_review_run_records_y_up_on_the_round(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out_default = tmp_path / "out-default"
    out_default.mkdir()
    _drive_review(stub, out_default, {"image": str(piece / "sample.svg"), "name": "sample"})
    default_body = json.loads((out_default / "sample.review.json").read_text(encoding="utf-8"))
    assert default_body["rounds"][-1]["y_up"] is False
    out = tmp_path / "out-up"
    out.mkdir()
    _drive_review(stub, out, {"image": str(piece / "sample.svg"), "name": "sample", "y-up": True})
    body = json.loads((out / "sample.review.json").read_text(encoding="utf-8"))
    assert body["rounds"][-1]["y_up"] is True


def test_marks_run_inherits_overrides_and_rejects_y_up(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    review_arg = str(piece / "sample.review.json")
    inherited = _call(
        stub,
        "run",
        _request("run", "canvas.marks", out, piece, {"review": review_arg, "name": "sample"}),
        out,
    )
    assert inherited.returncode == 0, inherited.stdout + inherited.stderr
    inherited_doc = json.loads((out / "sample.marks.json").read_text(encoding="utf-8"))
    assert inherited_doc["y_up"] is False
    assert inherited_doc["marks"][0]["points"] == [[50.0, 150.0], [60.0, 160.0], [80.0, 155.0]]
    assert inherited_doc["marks"][1]["bbox"] == [[180.0, 140.0], [280.0, 220.0]]
    forced = _call(
        stub,
        "run",
        _request(
            "run",
            "canvas.marks",
            out,
            piece,
            {"review": review_arg, "name": "sample", "y-up": True},
        ),
        out,
    )
    assert forced.returncode == 0, forced.stdout + forced.stderr
    written = json.loads((out / "sample.marks.json").read_text(encoding="utf-8"))
    assert written["y_up"] is True
    assert written["round"] == LAST_ROUND
    assert written["marks"][0]["points"] == [[50.0, -150.0], [60.0, -160.0], [80.0, -155.0]]
    assert written["marks"][1]["bbox"] == [[180.0, -220.0], [280.0, -140.0]]
    up_review = dict(json.loads((piece / "sample.review.json").read_text(encoding="utf-8")))
    up_review["rounds"] = [dict(entry, y_up=True) for entry in up_review["rounds"]]
    custom = tmp_path / "up.review.json"
    custom.write_text(json.dumps(up_review), encoding="utf-8")
    cleared = _call(
        stub,
        "run",
        _request(
            "run",
            "canvas.marks",
            out,
            piece,
            {"review": str(custom), "name": "up", "y-up": False},
        ),
        out,
    )
    assert cleared.returncode == 0, cleared.stdout + cleared.stderr
    cleared_doc = json.loads((out / "up.marks.json").read_text(encoding="utf-8"))
    assert cleared_doc["y_up"] is False
    assert cleared_doc["marks"][0]["points"] == [[50.0, 150.0], [60.0, 160.0], [80.0, 155.0]]
    bad = _call(
        stub,
        "run",
        _request(
            "run",
            "canvas.marks",
            out,
            piece,
            {"review": review_arg, "name": "sample", "y-up": "yes"},
        ),
        out,
    )
    assert bad.returncode != 0
    assert "y-up" in bad.stderr


def test_doctor_checks_vendor_and_serves(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    done = _call(stub, "doctor", _request("doctor", "canvas.review", out, out, {}), out)
    assert done.returncode == 0, done.stdout + done.stderr
    quick = {check["name"]: check for check in _result(out)["checks"]}
    assert quick["vendor"]["ok"] is True
    assert quick["version"]["ok"] is True
    full = _call(
        stub, "doctor", _request("doctor", "canvas.review", out, out, {}, depth="full"), out
    )
    assert full.returncode == 0, full.stdout + full.stderr
    assert all(check["ok"] for check in _result(out)["checks"])


def _get_scene(base: str, token: str) -> dict[str, Any]:
    """The ``/scene`` payload of a live review, through the token header."""
    request = urllib.request.Request(base + "/scene", headers={"X-Facet-Token": token})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


def test_review_run_with_grid_injects_locked_axes_and_saves_them(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    origin_x, origin_y, scale = 10.0, 20.0, 2.0
    input_path = out / "request.json"
    result_path = out / "result.json"
    input_path.write_text(
        json.dumps(
            _request(
                "run",
                "canvas.review",
                out,
                piece,
                {
                    "image": str(piece / "sample.svg"),
                    "name": "sample",
                    "origin": [origin_x, origin_y],
                    "scale": scale,
                    "y-up": True,
                    "grid-x": [{"label": "2", "at": 10}, {"label": "1", "at": 0}],
                    "grid-y": [{"label": "B", "at": 10}, {"label": "A", "at": 0}],
                    "grid-snap": 0.25,
                },
            )
        ),
        encoding="utf-8",
    )
    process = subprocess.Popen(
        [
            sys.executable,
            str(RUNNER),
            "run",
            "--input",
            str(input_path),
            "--result",
            str(result_path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=_environment(stub),
        cwd=out,
    )
    try:
        announced = _announced_url(process)
        base, _, query = announced.partition("?")
        token = query[len("token=") :]
        _wait_healthy(base)
        scene = _get_scene(base, token)
        by_id = {item["id"]: item for item in scene["elements"]}
        line = by_id["ag-grid-x-2"]
        assert line["type"] == "line" and line["locked"] is True
        assert line["strokeStyle"] == "dashed" and line["x"] == origin_x + 10 * scale
        assert by_id["ag-grid-x-2-label"]["text"] == "2"
        bar = by_id["ag-grid-y-B"]
        assert bar["type"] == "line" and bar["locked"] is True
        assert bar["strokeStyle"] == "dashed" and bar["y"] == origin_y - 10 * scale
        person = {"id": "k1", "type": "rectangle", "x": 1, "y": 2, "width": 3, "height": 4}
        saved = _post(base, "/save", token, {"elements": scene["elements"] + [person], "png": PNG})
        assert saved == {"round": 1}
        assert _post(base, "/done", token, {}) == {"done": True}
        assert process.wait(timeout=60) == 0
    finally:
        if process.poll() is None:
            process.kill()
    body = json.loads((out / "sample.review.json").read_text(encoding="utf-8"))
    assert body["rounds"][-1]["grid"] == {
        "x": [{"label": "1", "at": 0.0}, {"label": "2", "at": 10.0}],
        "y": [{"label": "A", "at": 0.0}, {"label": "B", "at": 10.0}],
        "snap": 0.25,
    }
    ids = [element["id"] for element in body["rounds"][-1]["elements"]]
    assert "ag-grid-x-2" in ids and "k1" in ids


def test_review_run_with_empty_grid_arrays_records_null_grid(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    _drive_review(
        stub,
        out,
        {
            "image": str(piece / "sample.svg"),
            "name": "sample",
            "grid-x": [],
            "grid-y": [],
            "grid-snap": 0.5,
        },
    )
    body = json.loads((out / "sample.review.json").read_text(encoding="utf-8"))
    assert body["rounds"][-1]["grid"] is None


def test_review_run_refuses_bad_grids(tmp_path: Path) -> None:
    stub = _stub_dir(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    base = {"image": str(piece / "sample.svg"), "name": "sample"}
    for extra, hint in [
        ({"grid-x": "nope"}, "a list of label/at axes"),
        ({"grid-y": [{"label": "A"}]}, "a string label and a number at"),
        ({"grid-x": [{"label": "1", "at": 0}], "grid-snap": -1}, "zero or above"),
    ]:
        done = _call(
            stub,
            "run",
            _request("run", "canvas.review", out, piece, {**base, **extra}),
            out,
        )
        assert done.returncode != 0
        assert hint in done.stderr
