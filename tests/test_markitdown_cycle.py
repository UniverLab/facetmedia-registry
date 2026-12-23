"""The markitdown run/verify/preview/doctor cycle, with stubbed SDK and converter.

The test stands in for the package environment: it runs ``runner.py`` as a
subprocess against a stub ``facet_runner_sdk`` and a stub ``markitdown``
module (plus empty stubs for the office extras the doctor proves), so the
cycle needs no third-party package installed. The stub converter derives
its Markdown from the source file's own stem, which proves the runner
converts the piece's source instead of a fixture.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "markitdown"
EXAMPLE_DOCX = PACKAGE / "examples" / "report.docx"
SOURCE = "report.docx"
NAME = "quarterly"
SUMMARY_MAX = 160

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
        self._models = {str(k): Path(str(v)) for k, v in (data.get("models") or {}).items()}

    @classmethod
    def from_file(cls, path):
        return cls(json.loads(Path(path).read_text()))

    def model_path(self, model_id):
        return self._models[model_id]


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

STUB_MARKITDOWN = """
from pathlib import Path as _Path


class _Result:
    def __init__(self, text):
        self.text_content = text


class MarkItDown:
    def __init__(self, *args, **kwargs):
        pass

    def convert(self, source, **kwargs):
        stem = _Path(str(source)).stem
        text = f"# {stem}\\n\\n| a | b |\\n| --- | --- |\\n| 1 | 2 |\\n\\n- item\\n"
        return _Result(text)
"""

STUB_DIST = '__version__ = "0.0.0"\n'

#: The office extras the doctor proves; empty stubs stand in for them.
STUB_MODULES = ("mammoth", "pptx", "openpyxl", "pandas", "lxml")

GOOD_INPUTS = {"source": SOURCE, "name": NAME}


def stub_dir(tmp_path: Path) -> Path:
    """The PYTHONPATH stub: SDK, markitdown and the office extras."""
    folder = tmp_path / "stub"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    (folder / "markitdown.py").write_text(STUB_MARKITDOWN, encoding="utf-8")
    for module in STUB_MODULES:
        (folder / f"{module}.py").write_text(STUB_DIST, encoding="utf-8")
    return folder


def environment(stub: Path) -> dict[str, str]:
    """The subprocess environment: stub first on the path."""
    return {**os.environ, "PYTHONPATH": str(stub)}


def request(
    verb: str,
    out: Path,
    piece: Path,
    inputs: dict[str, object],
    assets: tuple[Path, ...] = (),
    depth: str = "quick",
) -> dict[str, object]:
    """One runner request document for the stub SDK."""
    return {
        "protocol": 1,
        "verb": verb,
        "capability": "markitdown.convert",
        "depth": depth,
        "inputs": dict(inputs),
        "out_dir": str(out),
        "piece_dir": str(piece),
        "models": {},
        "assets": [str(path) for path in assets],
    }


def call(
    stub: Path,
    verb: str,
    payload: dict[str, object],
    tmp_path: Path,
    env: dict[str, str],
    tag: str,
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
    """One verb against the stubs; parses the result on exit zero."""
    input_path = tmp_path / f"{tag}-{verb}-request.json"
    result_path = tmp_path / f"{tag}-{verb}-result.json"
    input_path.write_text(json.dumps(payload), encoding="utf-8")
    done = subprocess.run(
        [
            sys.executable,
            str(PACKAGE / "runner.py"),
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
    if done.returncode != 0:
        return done, None
    return done, json.loads(result_path.read_text(encoding="utf-8"))


def fresh_piece(tmp_path: Path, tag: str) -> tuple[Path, Path, dict[str, str]]:
    """A piece dir holding the real example docx and an empty out dir."""
    piece = tmp_path / f"piece-{tag}"
    piece.mkdir(exist_ok=True)
    shutil.copy(EXAMPLE_DOCX, piece / SOURCE)
    out = tmp_path / f"out-{tag}"
    out.mkdir(exist_ok=True)
    return piece, out, environment(stub_dir(tmp_path / f"stub-{tag}"))


def converted_markdown(tmp_path: Path, tag: str) -> tuple[dict[str, Any], Path, dict[str, str]]:
    """A converted asset: the run result, its Markdown path and the env."""
    piece, out, env = fresh_piece(tmp_path, tag)
    stub = Path(env["PYTHONPATH"])
    _, result = call(stub, "run", request("run", out, piece, GOOD_INPUTS), tmp_path, env, tag)
    assert result is not None
    markdown = out / f"{NAME}.md"
    assert markdown.is_file()
    return result, markdown, env


def verify_one(tmp_path: Path, tag: str, markdown: Path, env: dict[str, str]) -> dict[str, Any]:
    """Verify one Markdown file and return its single entry."""
    stub = Path(env["PYTHONPATH"])
    _, result = call(
        stub,
        "verify",
        request("verify", markdown.parent, markdown.parent, GOOD_INPUTS, (markdown,)),
        tmp_path,
        env,
        f"{tag}-verify",
    )
    assert result is not None
    assert len(result["assets"]) == 1
    return result["assets"][0]


def test_run_converts_piece_source_and_preserves_structure(tmp_path: Path) -> None:
    result, markdown, _ = converted_markdown(tmp_path, "cycle")
    text = markdown.read_text(encoding="utf-8")
    assert "# report" in text
    assert "| a | b |" in text
    assert "- item" in text
    assert result["tool"]["name"] == "MarkItDown"
    (asset,) = result["assets"]
    assert asset["file"] == f"{NAME}.md"
    assert (asset["kind"], asset["mime"]) == ("document", "text/markdown")
    assert asset["params"] == GOOD_INPUTS
    assert Path(asset["inputs"][0]).name == SOURCE


def test_verify_passes_structured_markdown(tmp_path: Path) -> None:
    _, markdown, env = converted_markdown(tmp_path, "pass")
    entry = verify_one(tmp_path, "pass", markdown, env)
    assert entry["passed"] is True
    assert entry["file"] == markdown.name
    assert entry["metrics"]["headings"] >= 1
    assert entry["metrics"]["has_table"] is True
    assert entry["verifier"] == "markitdown"


def test_verify_rejects_plain_text_without_structure(tmp_path: Path) -> None:
    _, markdown, env = converted_markdown(tmp_path, "plain")
    markdown.write_text("just some words\nmore words, no structure\n", encoding="utf-8")
    entry = verify_one(tmp_path, "plain", markdown, env)
    assert entry["passed"] is False
    assert "heading" in entry["metrics"]["reason"]


def test_verify_rejects_heading_without_table_or_list(tmp_path: Path) -> None:
    _, markdown, env = converted_markdown(tmp_path, "prose")
    markdown.write_text("# Title\n\nSome prose without tables or lists.\n", encoding="utf-8")
    entry = verify_one(tmp_path, "prose", markdown, env)
    assert entry["passed"] is False
    assert "reason" in entry["metrics"]


def test_verify_rejects_list_without_heading(tmp_path: Path) -> None:
    _, markdown, env = converted_markdown(tmp_path, "list")
    markdown.write_text("- alpha\n- beta\n", encoding="utf-8")
    entry = verify_one(tmp_path, "list", markdown, env)
    assert entry["passed"] is False


def test_verify_rejects_missing_file(tmp_path: Path) -> None:
    _, markdown, env = converted_markdown(tmp_path, "missing")
    gone = markdown.parent / "gone.md"
    entry = verify_one(tmp_path, "missing", gone, env)
    assert entry["passed"] is False
    assert "error" in entry["metrics"]


def test_run_rejects_non_office_source(tmp_path: Path) -> None:
    piece, out, env = fresh_piece(tmp_path, "suffix")
    (piece / "notes.txt").write_text("# notes\n", encoding="utf-8")
    stub = Path(env["PYTHONPATH"])
    done, result = call(
        stub,
        "run",
        request("run", out, piece, {"source": "notes.txt", "name": NAME}),
        tmp_path,
        env,
        "suffix",
    )
    assert result is None
    assert done.returncode != 0


def test_run_rejects_bad_name(tmp_path: Path) -> None:
    piece, out, env = fresh_piece(tmp_path, "name")
    stub = Path(env["PYTHONPATH"])
    done, result = call(
        stub,
        "run",
        request("run", out, piece, {"source": SOURCE, "name": "Bad Name"}),
        tmp_path,
        env,
        "name",
    )
    assert result is None
    assert done.returncode != 0


def test_preview_writes_document_preview(tmp_path: Path) -> None:
    _, markdown, env = converted_markdown(tmp_path, "preview")
    stub = Path(env["PYTHONPATH"])
    _, result = call(
        stub,
        "preview",
        request("preview", markdown.parent, markdown.parent, GOOD_INPUTS, (markdown,)),
        tmp_path,
        env,
        "preview",
    )
    assert result is not None
    (entry,) = result["assets"]
    preview = markdown.parent / entry["preview"]
    data = json.loads(preview.read_text(encoding="utf-8"))
    assert data["kind"] == "document"
    assert data["headings"] >= 1
    assert len(data["summary"]) <= SUMMARY_MAX


def test_doctor_quick_and_full_pass(tmp_path: Path) -> None:
    _, _, env = converted_markdown(tmp_path, "doctor")
    stub = Path(env["PYTHONPATH"])
    out = tmp_path / "out-doctor"
    piece = tmp_path / "piece-doctor"
    out.mkdir(exist_ok=True)
    piece.mkdir(exist_ok=True)
    for depth in ("quick", "full"):
        _, result = call(
            stub,
            "doctor",
            request("doctor", out, piece, GOOD_INPUTS, depth=depth),
            tmp_path,
            env,
            f"doctor-{depth}",
        )
        assert result is not None
        assert result["checks"], depth
        assert all(check["ok"] for check in result["checks"]), (depth, result)
