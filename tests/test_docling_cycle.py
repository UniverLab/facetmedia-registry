"""The docling run/verify/preview/doctor cycle, with stubbed SDK and Docling.

Runs ``packages/docling/runner.py`` in a subprocess against a stub
``facet_runner_sdk``, a configurable ``torch`` stub (controlling CUDA
availability), and ``docling`` package stubs so CPU/CUDA/auto routing,
format selection, structure verification, ``check-previews.py`` schema
validation, and ``doctor`` checks run end-to-end without heavy downloads.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "docling"
EXAMPLE_PDF = PACKAGE / "examples" / "report.pdf"
SOURCE = "report.pdf"
NAME = "quarterly"
SUMMARY_MAX = 160
BOTH_ASSET_COUNT = 2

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

STUB_TORCH = """
import os

__version__ = "2.5.0"


class cuda:
    @staticmethod
    def is_available():
        return os.environ.get("DOCLING_STUB_CUDA", "0") == "1"
"""

STUB_DOCLING_ACCEL = """
class AcceleratorDevice:
    CPU = "CPU"
    CUDA = "CUDA"


class AcceleratorOptions:
    def __init__(self, *, device="CPU", num_threads=4):
        self.device = device
        self.num_threads = num_threads
"""

STUB_DOCLING_BASE = """
class InputFormat:
    PDF = "pdf"
"""

STUB_DOCLING_PIPELINE = """
class PdfPipelineOptions:
    def __init__(self, *, do_ocr=False, do_table_structure=True, accelerator_options=None):
        self.do_ocr = do_ocr
        self.do_table_structure = do_table_structure
        self.accelerator_options = accelerator_options
"""

STUB_DOCLING_CONVERTER = """
import json
import os
from pathlib import Path as _Path


class PdfFormatOption:
    def __init__(self, *, pipeline_options):
        self.pipeline_options = pipeline_options


class _Document:
    def __init__(self, stem):
        self._stem = stem

    def export_to_markdown(self):
        return (
            f"# {self._stem}\\n\\n"
            "## Regional Summary\\n\\n"
            "| Region | Q1 | Q2 | Growth |\\n"
            "| --- | --- | --- | --- |\\n"
            "| North | 120 | 138 | 15% |\\n"
            "| South | 95 | 108 | 14% |\\n"
        )

    def export_to_dict(self):
        return {
            "schema_name": "DoclingDocument",
            "name": self._stem,
            "body": {
                "self_ref": "#/body",
                "children": [
                    {"$ref": "#/texts/0"},
                    {"$ref": "#/texts/1"},
                    {"$ref": "#/tables/0"},
                ],
            },
            "texts": [
                {"self_ref": "#/texts/0", "label": "title", "text": self._stem},
                {"self_ref": "#/texts/1", "label": "section_header", "text": "Regional Summary"},
            ],
            "tables": [
                {
                    "self_ref": "#/tables/0",
                    "data": {
                        "num_rows": 3,
                        "num_cols": 4,
                        "table_cells": [
                            {
                                "text": "Region",
                                "start_row_offset_idx": 0,
                                "end_row_offset_idx": 1,
                                "start_col_offset_idx": 0,
                                "end_col_offset_idx": 1,
                            },
                            {
                                "text": "North",
                                "start_row_offset_idx": 1,
                                "end_row_offset_idx": 2,
                                "start_col_offset_idx": 0,
                                "end_col_offset_idx": 1,
                            },
                            {
                                "text": "138",
                                "start_row_offset_idx": 1,
                                "end_row_offset_idx": 2,
                                "start_col_offset_idx": 2,
                                "end_col_offset_idx": 3,
                            },
                            {
                                "text": "14%",
                                "start_row_offset_idx": 2,
                                "end_row_offset_idx": 3,
                                "start_col_offset_idx": 3,
                                "end_col_offset_idx": 4,
                            },
                        ],
                    },
                }
            ],
        }


class _Result:
    def __init__(self, stem):
        self.document = _Document(stem)


class DocumentConverter:
    def __init__(self, *, format_options=None):
        self.format_options = format_options or {}

    def convert(self, source):
        capture = os.environ.get("DOCLING_CAPTURE_FILE")
        if capture:
            pdf_opt = self.format_options["pdf"]
            opts = pdf_opt.pipeline_options
            payload = {
                "source": str(source),
                "do_ocr": opts.do_ocr,
                "do_table_structure": opts.do_table_structure,
                "device": opts.accelerator_options.device,
            }
            _Path(capture).write_text(json.dumps(payload), encoding="utf-8")
        return _Result(_Path(str(source)).stem)
"""

STUB_VERSION = '__version__ = "0.0.0"\n'
GOOD_INPUTS: dict[str, object] = {"source": SOURCE, "name": NAME}


def make_stub_dir(tmp_path: Path) -> Path:
    """Create PYTHONPATH stub modules for SDK, torch, docling, and doctor deps."""
    folder = tmp_path / "stub"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    (folder / "torch.py").write_text(STUB_TORCH, encoding="utf-8")
    for mod in ("docling_core", "docling_parse", "pypdfium2", "pydantic"):
        (folder / f"{mod}.py").write_text(STUB_VERSION, encoding="utf-8")

    docling_pkg = folder / "docling"
    dm_pkg = docling_pkg / "datamodel"
    dm_pkg.mkdir(parents=True, exist_ok=True)
    (docling_pkg / "__init__.py").write_text(STUB_VERSION, encoding="utf-8")
    (dm_pkg / "__init__.py").write_text("", encoding="utf-8")
    (dm_pkg / "accelerator_options.py").write_text(STUB_DOCLING_ACCEL, encoding="utf-8")
    (dm_pkg / "base_models.py").write_text(STUB_DOCLING_BASE, encoding="utf-8")
    (dm_pkg / "pipeline_options.py").write_text(STUB_DOCLING_PIPELINE, encoding="utf-8")
    (docling_pkg / "document_converter.py").write_text(STUB_DOCLING_CONVERTER, encoding="utf-8")
    return folder


def build_env(stub: Path, *, cuda: bool = False, capture: Path | None = None) -> dict[str, str]:
    """Build subprocess environment pointing PYTHONPATH at stub."""
    env = {
        **os.environ,
        "PYTHONPATH": str(stub),
        "DOCLING_STUB_CUDA": "1" if cuda else "0",
    }
    if capture is not None:
        env["DOCLING_CAPTURE_FILE"] = str(capture)
    return env


def make_request(
    verb: str,
    out: Path,
    piece: Path,
    inputs: dict[str, object],
    assets: tuple[Path, ...] = (),
    depth: str = "quick",
) -> dict[str, object]:
    """Build one runner request payload."""
    return {
        "protocol": 1,
        "verb": verb,
        "capability": "docling.extract",
        "depth": depth,
        "inputs": dict(inputs),
        "out_dir": str(out),
        "piece_dir": str(piece),
        "models": {},
        "assets": [str(path) for path in assets],
    }


def call_runner(
    verb: str,
    payload: dict[str, object],
    tmp_path: Path,
    env: dict[str, str],
    tag: str,
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
    """Run runner.py with one verb and return process + parsed result JSON."""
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


def fresh_piece(
    tmp_path: Path, tag: str, *, cuda: bool = False
) -> tuple[Path, Path, Path, dict[str, str], Path]:
    """Create piece dir with report.pdf, output dir, stub dir, env, and capture path."""
    piece = tmp_path / f"piece-{tag}"
    piece.mkdir(parents=True, exist_ok=True)
    shutil.copy(EXAMPLE_PDF, piece / SOURCE)
    out = tmp_path / f"out-{tag}"
    out.mkdir(parents=True, exist_ok=True)
    stub = make_stub_dir(tmp_path / f"stub-{tag}")
    capture = tmp_path / f"capture-{tag}.json"
    return piece, out, stub, build_env(stub, cuda=cuda, capture=capture), capture


def verify_one(tmp_path: Path, tag: str, asset: Path, env: dict[str, str]) -> dict[str, Any]:
    """Run verify on a single asset path and return its asset verdict."""
    _, result = call_runner(
        "verify",
        make_request("verify", asset.parent, asset.parent, GOOD_INPUTS, (asset,)),
        tmp_path,
        env,
        f"{tag}-{asset.suffix.lstrip('.')}",
    )
    assert result is not None
    assert len(result["assets"]) == 1
    return result["assets"][0]


def test_run_cpu_default_without_cuda_writes_both(tmp_path: Path) -> None:
    piece, out, _stub, env, capture = fresh_piece(tmp_path, "cpu-both", cuda=False)
    done, result = call_runner(
        "run", make_request("run", out, piece, GOOD_INPUTS), tmp_path, env, "cpu-both"
    )
    assert done.returncode == 0, done.stderr
    assert result is not None
    assert result["tool"]["name"] == "Docling"
    assert len(result["assets"]) == BOTH_ASSET_COUNT
    assert (out / f"{NAME}.md").is_file()
    assert (out / f"{NAME}.json").is_file()
    for asset in result["assets"]:
        assert asset["kind"] == "text"
        assert asset["properties"]["license"] == "MIT"
        assert asset["properties"]["device"] == "cpu"
        assert asset["properties"]["headings"] >= 1
        assert asset["properties"]["tables"] >= 1
    captured = json.loads(capture.read_text(encoding="utf-8"))
    assert captured["device"] == "CPU"
    assert captured["do_table_structure"] is True
    assert captured["do_ocr"] is False


def test_run_cuda_without_cuda_raises_and_fails(tmp_path: Path) -> None:
    piece, out, _stub, env, _capture = fresh_piece(tmp_path, "cuda-err", cuda=False)
    done, result = call_runner(
        "run",
        make_request("run", out, piece, {**GOOD_INPUTS, "device": "cuda"}),
        tmp_path,
        env,
        "cuda-err",
    )
    assert result is None
    assert done.returncode != 0
    assert "CUDA" in done.stderr


def test_run_cuda_and_auto_device_selection(tmp_path: Path) -> None:
    piece_c, out_c, _s1, env_c, cap_c = fresh_piece(tmp_path, "cuda-ok", cuda=True)
    _, res_c = call_runner(
        "run",
        make_request("run", out_c, piece_c, {**GOOD_INPUTS, "device": "cuda"}),
        tmp_path,
        env_c,
        "cuda-ok",
    )
    assert res_c is not None
    assert res_c["assets"][0]["properties"]["device"] == "cuda"
    assert json.loads(cap_c.read_text(encoding="utf-8"))["device"] == "CUDA"

    piece_a0, out_a0, _s2, env_a0, cap_a0 = fresh_piece(tmp_path, "auto-cpu", cuda=False)
    _, res_a0 = call_runner(
        "run",
        make_request("run", out_a0, piece_a0, {**GOOD_INPUTS, "device": "auto"}),
        tmp_path,
        env_a0,
        "auto-cpu",
    )
    assert res_a0 is not None
    assert res_a0["assets"][0]["properties"]["device"] == "cpu"
    assert json.loads(cap_a0.read_text(encoding="utf-8"))["device"] == "CPU"

    piece_a1, out_a1, _s3, env_a1, cap_a1 = fresh_piece(tmp_path, "auto-cuda", cuda=True)
    _, res_a1 = call_runner(
        "run",
        make_request("run", out_a1, piece_a1, {**GOOD_INPUTS, "device": "auto"}),
        tmp_path,
        env_a1,
        "auto-cuda",
    )
    assert res_a1 is not None
    assert res_a1["assets"][0]["properties"]["device"] == "cuda"
    assert json.loads(cap_a1.read_text(encoding="utf-8"))["device"] == "CUDA"


@pytest.mark.parametrize(
    ("fmt", "expected_files", "absent_files"),
    [
        ("markdown", (f"{NAME}.md",), (f"{NAME}.json",)),
        ("json", (f"{NAME}.json",), (f"{NAME}.md",)),
        ("both", (f"{NAME}.md", f"{NAME}.json"), ()),
    ],
)
def test_run_format_modes_and_ocr_flag(
    tmp_path: Path, fmt: str, expected_files: tuple[str, ...], absent_files: tuple[str, ...]
) -> None:
    piece, out, _stub, env, capture = fresh_piece(tmp_path, f"fmt-{fmt}", cuda=False)
    _, result = call_runner(
        "run",
        make_request("run", out, piece, {**GOOD_INPUTS, "format": fmt, "ocr": True}),
        tmp_path,
        env,
        f"fmt-{fmt}",
    )
    assert result is not None
    assert len(result["assets"]) == len(expected_files)
    for fname in expected_files:
        assert (out / fname).is_file()
    for fname in absent_files:
        assert not (out / fname).exists()
    assert json.loads(capture.read_text(encoding="utf-8"))["do_ocr"] is True


def test_run_rejects_non_pdf_and_bad_name(tmp_path: Path) -> None:
    piece, out, _stub, env, _cap = fresh_piece(tmp_path, "bad-in", cuda=False)
    (piece / "notes.docx").write_text("office", encoding="utf-8")
    done_ext, res_ext = call_runner(
        "run",
        make_request("run", out, piece, {"source": "notes.docx", "name": NAME}),
        tmp_path,
        env,
        "bad-ext",
    )
    assert res_ext is None and done_ext.returncode != 0

    done_name, res_name = call_runner(
        "run",
        make_request("run", out, piece, {"source": SOURCE, "name": "Bad Name"}),
        tmp_path,
        env,
        "bad-name",
    )
    assert res_name is None and done_name.returncode != 0


def test_verify_passes_valid_outputs_and_rejects_broken_markdown(tmp_path: Path) -> None:
    piece, out, _stub, env, _cap = fresh_piece(tmp_path, "vmd", cuda=False)
    call_runner("run", make_request("run", out, piece, GOOD_INPUTS), tmp_path, env, "vmd-run")
    md_path = out / f"{NAME}.md"
    json_path = out / f"{NAME}.json"

    ok_md = verify_one(tmp_path, "ok", md_path, env)
    ok_json = verify_one(tmp_path, "ok", json_path, env)
    assert ok_md["passed"] is True and ok_md["verifier"] == "docling"
    assert ok_json["passed"] is True and ok_json["verifier"] == "docling"

    md_path.write_text("# Only a heading\n\nNo table here.\n", encoding="utf-8")
    assert verify_one(tmp_path, "no-table", md_path, env)["passed"] is False

    md_path.write_text("| A | B |\n| --- | --- |\n| 1 | 2 |\n", encoding="utf-8")
    assert verify_one(tmp_path, "no-heading", md_path, env)["passed"] is False

    md_path.write_text("# Title\n\n| A | B |\n| --- | --- |\n| 1 |\n", encoding="utf-8")
    bad_cols = verify_one(tmp_path, "ragged", md_path, env)
    assert bad_cols["passed"] is False
    assert bad_cols["metrics"]["bad_tables"] == 1


def test_verify_rejects_broken_json_hierarchy_and_tables(tmp_path: Path) -> None:
    piece, out, _stub, env, _cap = fresh_piece(tmp_path, "vjson", cuda=False)
    call_runner("run", make_request("run", out, piece, GOOD_INPUTS), tmp_path, env, "vjson-run")
    json_path = out / f"{NAME}.json"
    valid_doc = json.loads(json_path.read_text(encoding="utf-8"))

    no_headings = {**valid_doc, "texts": [{"label": "text", "text": "plain"}]}
    json_path.write_text(json.dumps(no_headings), encoding="utf-8")
    assert verify_one(tmp_path, "no-h", json_path, env)["passed"] is False

    empty_body = {**valid_doc, "body": {"children": []}}
    json_path.write_text(json.dumps(empty_body), encoding="utf-8")
    assert verify_one(tmp_path, "empty-body", json_path, env)["passed"] is False

    oob_table = {
        **valid_doc,
        "tables": [
            {
                "data": {
                    "num_rows": 2,
                    "num_cols": 2,
                    "table_cells": [
                        {
                            "text": "A",
                            "start_row_offset_idx": 0,
                            "end_row_offset_idx": 1,
                            "start_col_offset_idx": 0,
                            "end_col_offset_idx": 1,
                        },
                        {
                            "text": "OOB",
                            "start_row_offset_idx": 2,
                            "end_row_offset_idx": 3,
                            "start_col_offset_idx": 0,
                            "end_col_offset_idx": 1,
                        },
                    ],
                }
            }
        ],
    }
    json_path.write_text(json.dumps(oob_table), encoding="utf-8")
    assert verify_one(tmp_path, "oob", json_path, env)["passed"] is False


def test_preview_validates_with_check_previews_script(tmp_path: Path) -> None:
    piece, out, _stub, env, _cap = fresh_piece(tmp_path, "prev", cuda=False)
    call_runner("run", make_request("run", out, piece, GOOD_INPUTS), tmp_path, env, "prev-run")
    md_path = out / f"{NAME}.md"
    json_path = out / f"{NAME}.json"
    _, result = call_runner(
        "preview",
        make_request("preview", out, piece, GOOD_INPUTS, (md_path, json_path)),
        tmp_path,
        env,
        "prev",
    )
    assert result is not None
    preview_paths = [out / entry["preview"] for entry in result["assets"]]
    schema = json.loads((ROOT / "schemas" / "preview" / "generic.schema.json").read_text())
    for preview_path in preview_paths:
        payload = json.loads(preview_path.read_text(encoding="utf-8"))
        assert set(payload) == set(schema["properties"])
        assert payload["preview"] == 1
        assert payload["kind"] == "text"
        assert len(payload["summary"]) <= SUMMARY_MAX
        assert all(
            isinstance(v, str | int | float | bool) or v is None for v in payload["fields"].values()
        )
    checked = subprocess.run(
        ["uv", "run", str(ROOT / "scripts" / "check-previews.py"), *map(str, preview_paths)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr


def test_doctor_quick_full_and_missing_import(tmp_path: Path) -> None:
    piece, out, stub, env, _cap = fresh_piece(tmp_path, "doc", cuda=False)
    for depth in ("quick", "full"):
        _, result = call_runner(
            "doctor",
            make_request("doctor", out, piece, GOOD_INPUTS, depth=depth),
            tmp_path,
            env,
            f"doc-{depth}",
        )
        assert result is not None
        checks = {c["name"]: c for c in result["checks"]}
        assert set(checks) == {"imports", "device", "pipeline"}
        assert all(c["ok"] for c in checks.values()), result

    (stub / "docling_parse.py").unlink()
    _, broken = call_runner(
        "doctor",
        make_request("doctor", out, piece, GOOD_INPUTS, depth="quick"),
        tmp_path,
        env,
        "doc-broken",
    )
    assert broken is not None
    imports_check = next(c for c in broken["checks"] if c["name"] == "imports")
    assert imports_check["ok"] is False
    assert imports_check["fix"] == "facet pull docling"


def test_doctor_full_with_cuda_reports_cuda_auto(tmp_path: Path) -> None:
    piece, out, _stub, env, _cap = fresh_piece(tmp_path, "doc-cuda", cuda=True)
    _, result = call_runner(
        "doctor",
        make_request("doctor", out, piece, GOOD_INPUTS, depth="full"),
        tmp_path,
        env,
        "doc-cuda",
    )
    assert result is not None
    checks = {c["name"]: c for c in result["checks"]}
    assert all(c["ok"] for c in checks.values()), result
    assert "auto->CUDA" in checks["device"]["detail"]


def test_verify_edge_cases_fences_null_headings_and_missing_files(tmp_path: Path) -> None:
    piece, out, _stub, env, _cap = fresh_piece(tmp_path, "vedge", cuda=False)
    call_runner("run", make_request("run", out, piece, GOOD_INPUTS), tmp_path, env, "vedge-run")
    md_path = out / f"{NAME}.md"
    json_path = out / f"{NAME}.json"
    valid_doc = json.loads(json_path.read_text(encoding="utf-8"))

    fenced_only = "```markdown\n# Fake Heading\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n```\n"
    md_path.write_text(fenced_only, encoding="utf-8")
    assert verify_one(tmp_path, "fenced", md_path, env)["passed"] is False

    empty_cells = "# Title\n\n| A | B |\n| --- | --- |\n|   |   |\n"
    md_path.write_text(empty_cells, encoding="utf-8")
    assert verify_one(tmp_path, "empty-cells", md_path, env)["passed"] is False

    one_col = "# Title\n\n| A |\n| --- |\n| 1 |\n"
    md_path.write_text(one_col, encoding="utf-8")
    assert verify_one(tmp_path, "one-col", md_path, env)["passed"] is False

    null_heading = {**valid_doc, "texts": [{"label": "title", "text": None}]}
    json_path.write_text(json.dumps(null_heading), encoding="utf-8")
    assert verify_one(tmp_path, "null-h", json_path, env)["passed"] is False

    txt_path = out / "other.txt"
    txt_path.write_text("plain", encoding="utf-8")
    assert verify_one(tmp_path, "bad-ext", txt_path, env)["passed"] is False
    assert verify_one(tmp_path, "missing", out / "absent.md", env)["passed"] is False


def test_run_rejects_non_string_format_and_null_source(tmp_path: Path) -> None:
    piece, out, _stub, env, _cap = fresh_piece(tmp_path, "bad-types", cuda=False)
    done_fmt, res_fmt = call_runner(
        "run",
        make_request("run", out, piece, {**GOOD_INPUTS, "format": 123}),
        tmp_path,
        env,
        "bad-fmt-type",
    )
    assert res_fmt is None and done_fmt.returncode != 0

    done_src, res_src = call_runner(
        "run",
        make_request("run", out, piece, {"source": None, "name": NAME}),
        tmp_path,
        env,
        "null-src",
    )
    assert res_src is None and done_src.returncode != 0
    assert "no source" in done_src.stderr
