"""The unlimited-svg runner against a stub SDK and stub transformers/torch.

The runner is a subprocess of the host ``python``. Its ``PYTHONPATH``
carries a stub ``facet_runner_sdk`` (the pull-time SDK surface), a stub
``torch`` module, and a stub ``transformers`` module whose ``pipeline``
records its arguments and returns a structured SVG — or fenced prose,
chat-style messages, empty SVG, or garbage depending on
``UNLIMITED_SVG_STUB_MODE`` — so the test proves run records, MIT
licensing, editability verification, image preview fields, and both doctor
depths without downloading model weights.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "unlimited-svg"
RUNNER = PACKAGE / "runner.py"
DIAGRAM_FIXTURE = PACKAGE / "examples" / "diagram.png"
EXPECTED_GROUPS = 3
EXPECTED_PATHS = 4
EXPECTED_TEXTS = 2
EXPECTED_EDITABLE = EXPECTED_PATHS + EXPECTED_TEXTS
PREVIEW_FIELDS = {
    "preview",
    "kind",
    "summary",
    "name",
    "prompt",
    "seed",
    "width",
    "height",
}

#: The pull-time SDK surface the runner touches; the real one is copied in.
STUB_SDK = """
import json
import sys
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
        result = self._verbs[verb](Request.from_file(values["--input"]))
        Path(values["--result"]).write_text(json.dumps(result))
        return 0

    def main(self):
        raise SystemExit(self.run(sys.argv[1:]))
"""

STUB_TORCH = """
__version__ = "2.13.0"
bfloat16 = "bfloat16"
"""

STUB_TRANSFORMERS = """
import json
import os
from pathlib import Path

__version__ = "5.15.0"
LOG = os.environ.get("UNLIMITED_SVG_STUB_LOG", "")
MODE = os.environ.get("UNLIMITED_SVG_STUB_MODE", "ok")

EDITABLE_SVG = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<svg version="1.1" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 160">'
    '<g id="grid"><path d="M0,40L256,40"/></g>'
    '<g id="nodes"><path d="M16,48H96V96H16Z"/>'
    '<text x="56" y="76">Ingest</text>'
    '<path d="M160,48H240V96H160Z"/>'
    '<text x="200" y="76">Vector</text></g>'
    '<g id="edges"><path d="M96,72L160,72"/></g>'
    '</svg>'
)


def _payload():
    if MODE == "garbage":
        return [{"generated_text": "not xml at all"}]
    if MODE == "empty":
        return [{"generated_text": '<svg xmlns="http://www.w3.org/2000/svg"></svg>'}]
    if MODE == "fenced":
        return [{"generated_text": f"Here is the SVG:\\n```svg\\n{EDITABLE_SVG}\\n```"}]
    if MODE == "chat":
        return [{"generated_text": [{"role": "assistant", "content": EDITABLE_SVG}]}]
    return [{"generated_text": EDITABLE_SVG}]


def pipeline(task, **kwargs):
    def run_pipe(image, **call_kwargs):
        if LOG:
            record = {
                "task": task,
                "pipeline_kwargs": kwargs,
                "call_kwargs": call_kwargs,
                "image_size": list(image.size),
            }
            Path(LOG).write_text(json.dumps(record), encoding="utf-8")
        return _payload()

    return run_pipe
"""


def _stub_modules(tmp_path: Path, *, transformers: bool = True, torch: bool = True) -> Path:
    """A directory holding the stub SDK and stub ML modules for PYTHONPATH."""
    folder = tmp_path / "stub-modules"
    folder.mkdir(exist_ok=True)
    (folder / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    tf_stub = folder / "transformers.py"
    if transformers:
        tf_stub.write_text(STUB_TRANSFORMERS, encoding="utf-8")
    else:
        tf_stub.unlink(missing_ok=True)
    torch_stub = folder / "torch.py"
    if torch:
        torch_stub.write_text(STUB_TORCH, encoding="utf-8")
    else:
        torch_stub.unlink(missing_ok=True)
    return folder


def _piece(tmp_path: Path) -> Path:
    """The piece dir holding a copy of the complex diagram fixture PNG."""
    piece = tmp_path / "piece"
    piece.mkdir(exist_ok=True)
    (piece / "diagram.png").write_bytes(DIAGRAM_FIXTURE.read_bytes())
    return piece


def _request(
    verb: str,
    out_dir: Path,
    piece_dir: Path,
    assets: tuple[Path, ...] = (),
    inputs: dict[str, object] | None = None,
    depth: str = "quick",
) -> dict[str, object]:
    if inputs is None:
        inputs = {"image": "diagram.png", "name": "diagram"}
    return {
        "protocol": 1,
        "verb": verb,
        "capability": "unlimited-svg.vectorize",
        "depth": depth,
        "inputs": inputs,
        "out_dir": str(out_dir),
        "piece_dir": str(piece_dir),
        "assets": [str(path) for path in assets],
    }


def _call(
    verb: str,
    request: dict[str, object],
    tmp_path: Path,
    env: dict[str, str],
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
    input_path = tmp_path / f"{verb}-request.json"
    result_path = tmp_path / f"{verb}-result.json"
    input_path.write_text(json.dumps(request), encoding="utf-8")
    result_path.unlink(missing_ok=True)
    done = subprocess.run(
        [
            sys.executable,
            str(RUNNER),
            verb,
            "--input",
            str(input_path),
            "--result",
            str(result_path),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else None
    return done, result


def _environment(stub_dir: Path, tmp_path: Path, mode: str = "ok") -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONPATH": str(stub_dir),
        "UNLIMITED_SVG_STUB_LOG": str(tmp_path / "pipeline-args.json"),
        "UNLIMITED_SVG_STUB_MODE": mode,
    }


def _run_ok(
    tmp_path: Path, inputs: dict[str, object] | None = None, mode: str = "ok"
) -> tuple[Path, Path, dict[str, Any]]:
    stub_dir = _stub_modules(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    piece = _piece(tmp_path)
    done, result = _call(
        "run",
        _request("run", out_dir, piece, inputs=inputs),
        tmp_path,
        _environment(stub_dir, tmp_path, mode=mode),
    )
    assert done.returncode == 0, done.stderr
    assert result is not None
    return out_dir, piece, result


def test_run_vectorizes_diagram_into_named_svg_with_mit_record(tmp_path: Path) -> None:
    out_dir, _piece_dir, result = _run_ok(tmp_path)
    assert result["tool"]["name"] == "Unlimited-SVG"
    (asset,) = result["assets"]
    assert asset["file"] == "diagram.svg"
    assert asset["name"] == "diagram"
    assert asset["kind"] == "image"
    assert asset["mime"] == "image/svg+xml"
    assert asset["properties"] == {
        "width": 256,
        "height": 160,
        "license": "MIT",
        "model": "baidu/Unlimited-SVG",
    }
    assert asset["params"]["license"] == "MIT"
    assert asset["seed"] == 0
    assert asset["inputs"] == ["diagram.png"]
    assert (out_dir / "diagram.svg").is_file()

    recorded = json.loads((tmp_path / "pipeline-args.json").read_text(encoding="utf-8"))
    assert recorded["task"] == "image-text-to-text"
    assert recorded["pipeline_kwargs"]["model"] == "baidu/Unlimited-SVG"
    assert recorded["pipeline_kwargs"]["torch_dtype"] == "bfloat16"
    assert recorded["pipeline_kwargs"]["device_map"] == "cpu"
    assert recorded["call_kwargs"]["text"] == "<image> SVG:"
    assert recorded["image_size"] == [256, 160]


def test_run_extracts_svg_from_fenced_and_chat_outputs(tmp_path: Path) -> None:
    for mode in ("fenced", "chat"):
        case_dir = tmp_path / mode
        case_dir.mkdir()
        out_dir, _piece_dir, _result = _run_ok(case_dir, mode=mode)
        content = (out_dir / "diagram.svg").read_text(encoding="utf-8")
        assert content.startswith("<svg ")
        assert content.endswith("</svg>")


def _run_fails(tmp_path: Path, inputs: dict[str, object]) -> None:
    stub_dir = _stub_modules(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    piece = _piece(tmp_path)
    done, result = _call(
        "run",
        _request("run", out_dir, piece, inputs=inputs),
        tmp_path,
        _environment(stub_dir, tmp_path),
    )
    assert done.returncode != 0
    assert result is None


def test_run_rejects_missing_or_invalid_inputs(tmp_path: Path) -> None:
    _run_fails(tmp_path, {"image": "absent.png", "name": "diagram"})
    piece = _piece(tmp_path)
    (piece / "notes.txt").write_text("not an image", encoding="utf-8")
    _run_fails(tmp_path, {"image": "notes.txt", "name": "diagram"})
    _run_fails(tmp_path, {"image": "diagram.png"})
    _run_fails(tmp_path, {"image": "diagram.png", "name": "BAD NAME"})


def test_verify_passes_complex_diagram_and_checks_editability(tmp_path: Path) -> None:
    out_dir, piece, _result = _run_ok(tmp_path)
    stub_dir = _stub_modules(tmp_path)
    _done, result = _call(
        "verify",
        _request("verify", out_dir, piece, assets=(out_dir / "diagram.svg",)),
        tmp_path,
        _environment(stub_dir, tmp_path),
    )
    assert result is not None
    (asset,) = result["assets"]
    assert asset["passed"] is True
    assert asset["verifier"] == "unlimited-svg"
    assert asset["thresholds"] == {"min_bytes": 1, "min_editable_elements": 1}
    metrics = asset["metrics"]
    assert metrics["root"] == "svg"
    assert metrics["bytes"] > 0
    assert metrics["group_count"] == EXPECTED_GROUPS
    assert metrics["path_count"] == EXPECTED_PATHS
    assert metrics["text_count"] == EXPECTED_TEXTS
    assert metrics["editable_elements"] == EXPECTED_EDITABLE
    assert metrics["license"] == "MIT"


def _verify_one(tmp_path: Path, payload: bytes) -> dict[str, Any]:
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    piece = _piece(tmp_path)
    asset = out_dir / "diagram.svg"
    asset.write_bytes(payload)
    stub_dir = _stub_modules(tmp_path)
    _done, result = _call(
        "verify",
        _request("verify", out_dir, piece, assets=(asset,)),
        tmp_path,
        _environment(stub_dir, tmp_path),
    )
    assert result is not None
    (entry,) = result["assets"]
    return entry


def test_verify_accepts_text_only_and_path_only_editable_svgs(tmp_path: Path) -> None:
    text_only = _verify_one(
        tmp_path / "text",
        b'<svg xmlns="http://www.w3.org/2000/svg"><text x="10" y="20">Label</text></svg>',
    )
    assert text_only["passed"] is True
    assert text_only["metrics"]["text_count"] == 1
    assert text_only["metrics"]["path_count"] == 0
    assert text_only["metrics"]["editable_elements"] == 1

    path_only = _verify_one(
        tmp_path / "path",
        b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0,0L10,10"/></svg>',
    )
    assert path_only["passed"] is True
    assert path_only["metrics"]["path_count"] == 1
    assert path_only["metrics"]["text_count"] == 0
    assert path_only["metrics"]["editable_elements"] == 1


def test_verify_fails_corrupt_pathless_group_only_and_wrong_root(tmp_path: Path) -> None:
    corrupt = _verify_one(tmp_path / "corrupt", b"not xml at all")
    assert corrupt["passed"] is False
    assert corrupt["verifier"] == "unlimited-svg"
    assert corrupt["metrics"]["license"] == "MIT"

    empty = _verify_one(tmp_path / "empty", b'<svg xmlns="http://www.w3.org/2000/svg"></svg>')
    assert empty["passed"] is False
    assert empty["metrics"]["editable_elements"] == 0

    group_only = _verify_one(
        tmp_path / "group",
        b'<svg xmlns="http://www.w3.org/2000/svg"><g id="empty"></g></svg>',
    )
    assert group_only["passed"] is False
    assert group_only["metrics"]["group_count"] == 1
    assert group_only["metrics"]["editable_elements"] == 0

    wrong_root = _verify_one(tmp_path / "wrong", b"<html><path d='M0,0'/></html>")
    assert wrong_root["passed"] is False


def test_verify_fails_a_missing_file(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    piece = _piece(tmp_path)
    stub_dir = _stub_modules(tmp_path)
    _done, result = _call(
        "verify",
        _request("verify", out_dir, piece, assets=(out_dir / "absent.svg",)),
        tmp_path,
        _environment(stub_dir, tmp_path),
    )
    assert result is not None
    (entry,) = result["assets"]
    assert entry["passed"] is False
    assert entry["metrics"]["license"] == "MIT"


def test_preview_writes_the_image_schema_fields(tmp_path: Path) -> None:
    out_dir, piece, _result = _run_ok(tmp_path)
    stub_dir = _stub_modules(tmp_path)
    _done, result = _call(
        "preview",
        _request("preview", out_dir, piece, assets=(out_dir / "diagram.svg",)),
        tmp_path,
        _environment(stub_dir, tmp_path),
    )
    assert result is not None
    (entry,) = result["assets"]
    assert entry == {
        "file": "diagram.svg",
        "preview": "diagram.svg.preview.json",
        "images": [],
    }
    data = json.loads((out_dir / "diagram.svg.preview.json").read_text(encoding="utf-8"))
    assert set(data) == PREVIEW_FIELDS
    assert data["preview"] == 1
    assert data["kind"] == "image"
    assert data["name"] == "diagram"
    assert data["prompt"] == "vectorize of diagram"
    assert data["seed"] == 0
    assert (data["width"], data["height"]) == (256, 160)


def test_doctor_quick_reports_the_stub_imports(tmp_path: Path) -> None:
    stub_dir = _stub_modules(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    _done, result = _call(
        "doctor",
        _request("doctor", out_dir, _piece(tmp_path)),
        tmp_path,
        _environment(stub_dir, tmp_path),
    )
    assert result is not None
    (check,) = result["checks"]
    assert check["name"] == "imports"
    assert check["ok"] is True
    assert "transformers" in check["detail"]
    assert "torch" in check["detail"]


def test_doctor_quick_fails_without_transformers(tmp_path: Path) -> None:
    stub_dir = _stub_modules(tmp_path, transformers=False)
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    _done, result = _call(
        "doctor",
        _request("doctor", out_dir, _piece(tmp_path)),
        tmp_path,
        _environment(stub_dir, tmp_path),
    )
    assert result is not None
    (check,) = result["checks"]
    assert check["name"] == "imports"
    assert check["ok"] is False
    assert check["fix"] == "facet pull unlimited-svg"


def test_doctor_full_runs_synthetic_diagram_vectorize(tmp_path: Path) -> None:
    stub_dir = _stub_modules(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    _done, result = _call(
        "doctor",
        _request("doctor", out_dir, _piece(tmp_path), depth="full"),
        tmp_path,
        _environment(stub_dir, tmp_path),
    )
    assert result is not None
    assert [check["name"] for check in result["checks"]] == ["imports", "trace"]
    assert all(check["ok"] for check in result["checks"])


def test_doctor_full_fails_when_output_has_no_editable_elements(tmp_path: Path) -> None:
    stub_dir = _stub_modules(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    _done, result = _call(
        "doctor",
        _request("doctor", out_dir, _piece(tmp_path), depth="full"),
        tmp_path,
        _environment(stub_dir, tmp_path, mode="empty"),
    )
    assert result is not None
    trace = result["checks"][-1]
    assert trace["name"] == "trace"
    assert trace["ok"] is False
    assert trace["fix"] == "facet pull unlimited-svg"
