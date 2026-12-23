"""The typst pull/run/verify/preview/doctor cycle with stubbed Typst and SDK.

Exercises ``packages/typst/typst_bin.py`` and ``packages/typst/runner.py``
against a stub ``facet_runner_sdk``, a stub ``pypdfium2`` (backed by real
Pillow images), and an executable stub ``typst`` binary (both directly and
packed inside a real ``.tar.xz`` model archive). Covers ``typst.document``,
``typst.plot`` (PNG and SVG), and ``typst.slides`` (with ordered speaker
notes), plus fail-shut paths for missing binaries, compile failures,
corrupt artifacts, and invalid slide notes.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tarfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "typst"
RUNNER = PACKAGE / "runner.py"
IMAGE_SCHEMA: dict[str, Any] = json.loads(
    (ROOT / "schemas" / "preview" / "image.schema.json").read_text("utf-8")
)
IMAGE_PREVIEW_FIELDS = set(IMAGE_SCHEMA["required"])
MODEL_ID = "typst-0.15.1-linux-x86_64"
ARCHIVE_SUBDIR = "typst-x86_64-unknown-linux-musl"
SUMMARY_MAX = 160
PREVIEW_SCALE_144_W = 1190
PREVIEW_SCALE_144_H = 1684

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
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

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
        Path(values["--result"]).write_text(json.dumps(result), encoding="utf-8")
        return 0

    def main(self):
        raise SystemExit(self.run(sys.argv[1:]))
"""

STUB_PYPDFIUM2 = """
import re
from pathlib import Path
from PIL import Image

__version__ = "5.15.2-stub"
_PAGES_RE = re.compile(rb"%PAGES=(\\d+)")


class _Bitmap:
    def __init__(self, width, height):
        self._image = Image.new("RGB", (width, height), color=(244, 240, 234))

    def to_pil(self):
        return self._image


class _Page:
    def render(self, scale=1.0):
        return _Bitmap(max(1, round(595 * scale)), max(1, round(842 * scale)))

    def close(self):
        pass


class PdfDocument:
    def __init__(self, path):
        raw = Path(path).read_bytes()
        if not raw.startswith(b"%PDF-") or b"CORRUPT" in raw:
            raise RuntimeError("invalid PDF bytes")
        match = _PAGES_RE.search(raw)
        self._pages = int(match.group(1)) if match else 1

    def __len__(self):
        return self._pages

    def __getitem__(self, index):
        if index < 0 or index >= self._pages:
            raise IndexError(index)
        return _Page()

    def close(self):
        pass
"""

STUB_TYPST = """#!__PYTHON__
import json
import os
import sys
from pathlib import Path
from PIL import Image


def _record():
    log = os.environ.get("STUB_TYPST_LOG")
    if not log:
        return
    root = Path.cwd()
    entry = {
        "argv": sys.argv[1:],
        "cwd": os.getcwd(),
        "cache_path": os.environ.get("TYPST_PACKAGE_CACHE_PATH", ""),
        "files": sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()),
    }
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\\n")


def _compile(args):
    if os.environ.get("STUB_COMPILE_FAIL") == "1":
        print("error: unknown variable", file=sys.stderr)
        return 1
    fmt = "pdf"
    ppi = 144
    if "--format" in args:
        fmt = args[args.index("--format") + 1]
    if "--ppi" in args:
        ppi = int(args[args.index("--ppi") + 1])
    positional = []
    idx = 0
    while idx < len(args):
        if args[idx] in ("--root", "--format", "--ppi"):
            idx += 2
            continue
        positional.append(args[idx])
        idx += 1
    src = Path(positional[0])
    out = Path(positional[1])
    if os.environ.get("STUB_SKIP_OUTPUT") == "1":
        return 0
    if fmt == "pdf":
        pages = int(os.environ.get("STUB_PDF_PAGES", "2"))
        if "doctor" in src.name:
            pages = 1
        out.write_bytes(f"%PDF-1.4\\n%PAGES={pages}\\n".encode("ascii"))
        return 0
    if fmt == "png":
        w = max(1, round(300 * ppi / 72))
        h = max(1, round(200 * ppi / 72))
        Image.new("RGB", (w, h), color=(135, 34, 44)).save(out)
        return 0
    if fmt == "svg":
        out.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="400pt" height="240pt">'
            '<rect width="400" height="240" fill="#f4f0ea"/>'
            '<path d="M10 10 L200 120" stroke="#87222c"/></svg>\\n',
            encoding="utf-8",
        )
        return 0
    return 2


def main():
    _record()
    args = sys.argv[1:]
    if args == ["--version"]:
        print("typst 0.15.1 (stub)")
        return 0
    if args[:1] == ["compile"]:
        return _compile(args[1:])
    print(f"unknown args: {args}", file=sys.stderr)
    return 2


raise SystemExit(main())
"""


@dataclass(frozen=True)
class RunContext:
    """Shared request coordinates for runner subprocess invocations."""

    tmp_path: Path
    capability: str
    piece_dir: Path
    out_dir: Path
    env: dict[str, str]
    models: dict[str, str] | None = None


def _write_stub_binary(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(STUB_TYPST.replace("__PYTHON__", sys.executable), encoding="utf-8")
    path.chmod(0o755)
    return path


def _make_tar_xz(archive: Path, stub_script: Path) -> Path:
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "w:xz") as bundle:
        bundle.add(stub_script, arcname=f"{ARCHIVE_SUBDIR}/typst")
    return archive


def _setup_env(tmp_path: Path, *, with_path_bin: bool = False) -> tuple[Path, dict[str, str]]:
    sdk_dir = tmp_path / "sdk"
    sdk_dir.mkdir(exist_ok=True)
    (sdk_dir / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    (sdk_dir / "pypdfium2.py").write_text(STUB_PYPDFIUM2, encoding="utf-8")

    env = dict(os.environ)
    env["PYTHONPATH"] = str(sdk_dir)
    env.pop("TYPST_BIN", None)
    env.pop("TYPST_HOME", None)
    env.pop("TYPST_PACKAGE_CACHE_PATH", None)
    if with_path_bin:
        bin_dir = tmp_path / "bin"
        _write_stub_binary(bin_dir / "typst")
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    else:
        env["PATH"] = str(tmp_path / "empty-bin")
        (tmp_path / "empty-bin").mkdir(exist_ok=True)
    return sdk_dir, env


def _invoke(
    ctx: RunContext,
    verb: str,
    inputs: dict[str, Any],
    *,
    assets: list[Path] | None = None,
    depth: str = "quick",
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
    req_file = ctx.tmp_path / f"{verb}_req.json"
    res_file = ctx.tmp_path / f"{verb}_res.json"
    req_file.write_text(
        json.dumps(
            {
                "verb": verb,
                "capability": ctx.capability,
                "depth": depth,
                "inputs": inputs,
                "out_dir": str(ctx.out_dir),
                "piece_dir": str(ctx.piece_dir),
                "assets": [str(path) for path in (assets or [])],
                "models": ctx.models or {},
            }
        ),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(RUNNER), verb, "--input", str(req_file), "--result", str(res_file)],
        capture_output=True,
        text=True,
        env=ctx.env,
        check=False,
    )
    payload = json.loads(res_file.read_text(encoding="utf-8")) if res_file.is_file() else None
    return proc, payload


def _assert_image_preview(data: dict[str, Any]) -> None:
    assert set(data) == IMAGE_PREVIEW_FIELDS
    assert data["preview"] == 1
    assert data["kind"] == "image"
    assert isinstance(data["summary"], str) and len(data["summary"]) <= SUMMARY_MAX
    assert re.fullmatch(IMAGE_SCHEMA["properties"]["name"]["pattern"], data["name"])
    assert isinstance(data["prompt"], str) and len(data["prompt"]) >= 1
    assert isinstance(data["seed"], int) and data["seed"] >= 0
    assert isinstance(data["width"], int) and data["width"] >= 1
    assert isinstance(data["height"], int) and data["height"] >= 1


def test_document_cycle_from_tar_xz_archive(tmp_path: Path) -> None:
    _sdk_dir, env = _setup_env(tmp_path)
    stub_src = _write_stub_binary(tmp_path / "src_bin" / "typst")
    archive = _make_tar_xz(tmp_path / "models" / "typst-x86_64-unknown-linux-musl.tar.xz", stub_src)
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    (piece_dir / "report.typ").write_text("= Report\n", encoding="utf-8")
    (piece_dir / "macros.typ").write_text("#let x = 1\n", encoding="utf-8")
    out_dir = piece_dir / ".facet-tmp-out"
    out_dir.mkdir()

    log_file = tmp_path / "typst.log"
    env["STUB_TYPST_LOG"] = str(log_file)
    env["STUB_PDF_PAGES"] = "2"
    cache_dir = tmp_path / "typst-cache"
    env["TYPST_PACKAGE_CACHE_PATH"] = str(cache_dir)

    inputs = {"main": "report.typ", "name": "report", "ppi": 144}
    ctx = RunContext(
        tmp_path=tmp_path,
        capability="typst.document",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
        models={MODEL_ID: str(archive)},
    )

    proc, run_res = _invoke(ctx, "run", inputs)
    assert proc.returncode == 0, proc.stderr
    assert run_res is not None
    assert run_res["tool"] == {"name": "Typst", "version": "0.15.1"}
    assert len(run_res["assets"]) == 1
    asset = run_res["assets"][0]
    assert asset["file"] == "report.pdf"
    assert asset["kind"] == "document"
    assert asset["mime"] == "application/pdf"
    assert asset["properties"] == {"page_count": 2}
    pdf_path = out_dir / "report.pdf"
    assert pdf_path.is_file()

    marker = archive.parent / "_typst-0.15.1-linux-x86_64" / ".sha256"
    assert marker.is_file()
    entries = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    assert len(entries) == 1
    assert entries[0]["cache_path"] == str(cache_dir)
    assert "macros.typ" in entries[0]["files"]
    assert not any(f.startswith(".facet-tmp-out") for f in entries[0]["files"])

    proc_v, ver_res = _invoke(ctx, "verify", inputs, assets=[pdf_path])
    assert proc_v.returncode == 0, proc_v.stderr
    assert ver_res is not None
    assert ver_res["assets"] == [
        {
            "file": "report.pdf",
            "passed": True,
            "metrics": {"page_count": 2},
            "thresholds": {"page_count_min": 1},
            "verifier": "pypdfium2",
        }
    ]
    assert len(log_file.read_text(encoding="utf-8").splitlines()) == 1

    proc_p, prev_res = _invoke(ctx, "preview", inputs, assets=[pdf_path])
    assert proc_p.returncode == 0, proc_p.stderr
    assert prev_res is not None
    assert prev_res["assets"] == [
        {"file": "report.pdf", "preview": "report.pdf.preview.json", "images": []}
    ]
    preview_json = json.loads((out_dir / "report.pdf.preview.json").read_text(encoding="utf-8"))
    assert preview_json == {
        "preview": 1,
        "kind": "document",
        "summary": "report.pdf · 2 pages",
        "page_count": 2,
        "pages": ["preview/page-01.png", "preview/page-02.png"],
    }
    with Image.open(out_dir / "preview" / "page-01.png") as img:
        assert img.size == (PREVIEW_SCALE_144_W, PREVIEW_SCALE_144_H)
    assert (out_dir / "preview" / "page-02.png").is_file()


def test_plot_png_and_svg_validate_against_image_schema(tmp_path: Path) -> None:
    _sdk_dir, env = _setup_env(tmp_path, with_path_bin=True)
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    (piece_dir / "plot.typ").write_text("#rect(width: 100pt, height: 60pt)\n", encoding="utf-8")

    for fmt, expected_mime in (("png", "image/png"), ("svg", "image/svg+xml")):
        out_dir = tmp_path / f"out-{fmt}"
        out_dir.mkdir()
        inputs = {"main": "plot.typ", "name": f"chart-{fmt}", "format": fmt, "ppi": 144}
        ctx = RunContext(
            tmp_path=tmp_path,
            capability="typst.plot",
            piece_dir=piece_dir,
            out_dir=out_dir,
            env=env,
        )
        proc, run_res = _invoke(ctx, "run", inputs)
        assert proc.returncode == 0, proc.stderr
        assert run_res is not None
        asset = run_res["assets"][0]
        assert asset["kind"] == "image"
        assert asset["mime"] == expected_mime
        asset_path = out_dir / asset["file"]

        proc_v, ver_res = _invoke(ctx, "verify", inputs, assets=[asset_path])
        assert proc_v.returncode == 0, proc_v.stderr
        assert ver_res is not None and ver_res["assets"][0]["passed"] is True

        proc_p, _prev_res = _invoke(ctx, "preview", inputs, assets=[asset_path])
        assert proc_p.returncode == 0, proc_p.stderr
        preview_data = json.loads(
            (out_dir / f"{asset_path.name}.preview.json").read_text(encoding="utf-8")
        )
        _assert_image_preview(preview_data)


def test_slides_orders_notes_and_rejects_bad_notes(tmp_path: Path) -> None:
    _sdk_dir, env = _setup_env(tmp_path, with_path_bin=True)
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    (piece_dir / "slides.typ").write_text("= Slide 1\n#pagebreak()\n= Slide 2\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    env["STUB_PDF_PAGES"] = "2"

    inputs = {
        "main": "slides.typ",
        "name": "talk",
        "ppi": 144,
        "notes": [
            {"page": 2, "text": "Second slide note"},
            {"page": 1, "text": "First slide note"},
        ],
    }
    ctx = RunContext(
        tmp_path=tmp_path,
        capability="typst.slides",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    proc, run_res = _invoke(ctx, "run", inputs)
    assert proc.returncode == 0, proc.stderr
    assert run_res is not None
    pdf_path = out_dir / "talk.pdf"

    proc_p, _prev_res = _invoke(ctx, "preview", inputs, assets=[pdf_path])
    assert proc_p.returncode == 0, proc_p.stderr
    preview_data = json.loads((out_dir / "talk.pdf.preview.json").read_text(encoding="utf-8"))
    assert preview_data["notes"] == [
        {"page": 1, "text": "First slide note"},
        {"page": 2, "text": "Second slide note"},
    ]

    bad_inputs = {
        "main": "slides.typ",
        "name": "talk",
        "ppi": 144,
        "notes": [{"page": 3, "text": "Beyond deck"}],
    }
    proc_bad_run, _ = _invoke(ctx, "run", bad_inputs)
    assert proc_bad_run.returncode != 0

    proc_bad_ver, ver_bad = _invoke(ctx, "verify", bad_inputs, assets=[pdf_path])
    assert proc_bad_ver.returncode == 0
    assert ver_bad is not None and ver_bad["assets"][0]["passed"] is False

    dup_inputs = {
        "main": "slides.typ",
        "name": "talk",
        "ppi": 144,
        "notes": [{"page": 1, "text": "A"}, {"page": 1, "text": "B"}],
    }
    proc_dup_run, _ = _invoke(ctx, "run", dup_inputs)
    assert proc_dup_run.returncode != 0
    proc_dup_ver, ver_dup = _invoke(ctx, "verify", dup_inputs, assets=[pdf_path])
    assert proc_dup_ver.returncode == 0
    assert ver_dup is not None and ver_dup["assets"][0]["passed"] is False

    no_notes_inputs = {"main": "slides.typ", "name": "talk", "ppi": 144}
    proc_no_notes, run_no_notes = _invoke(ctx, "run", no_notes_inputs)
    assert proc_no_notes.returncode == 0, proc_no_notes.stderr
    assert run_no_notes is not None
    assert run_no_notes["assets"][0]["properties"]["notes"] == 0
    proc_p2, _ = _invoke(ctx, "preview", no_notes_inputs, assets=[pdf_path])
    assert proc_p2.returncode == 0, proc_p2.stderr
    assert json.loads((out_dir / "talk.pdf.preview.json").read_text("utf-8"))["notes"] == []


def test_typst_bin_precedence_and_fail_shut(tmp_path: Path) -> None:
    _sdk_dir, env = _setup_env(tmp_path, with_path_bin=True)
    override = _write_stub_binary(tmp_path / "override" / "typst")
    archive_bin = _write_stub_binary(tmp_path / "arc_bin" / "typst")
    archive = _make_tar_xz(tmp_path / "models" / "typst.tar.xz", archive_bin)
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    (piece_dir / "doc.typ").write_text("= Doc\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    env["TYPST_BIN"] = str(override)
    ctx = RunContext(
        tmp_path=tmp_path,
        capability="typst.document",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
        models={MODEL_ID: str(archive)},
    )
    proc_ok, ok_res = _invoke(ctx, "doctor", {}, depth="full")
    assert proc_ok.returncode == 0, proc_ok.stderr
    assert ok_res is not None
    assert str(override) in {c["name"]: c for c in ok_res["checks"]}["typst"]["detail"]

    env["TYPST_BIN"] = str(tmp_path / "missing-typst")
    proc_doc, doc_res = _invoke(ctx, "doctor", {}, depth="quick")
    assert proc_doc.returncode == 0
    assert doc_res is not None
    checks = {check["name"]: check for check in doc_res["checks"]}
    assert checks["imports"]["ok"] is True
    assert checks["typst"]["ok"] is False
    assert checks["typst"]["fix"] == "facet pull typst"

    env.pop("TYPST_BIN")
    proc_mod, mod_res = _invoke(ctx, "doctor", {}, depth="quick")
    assert proc_mod.returncode == 0, proc_mod.stderr
    assert mod_res is not None
    mod_detail = {c["name"]: c for c in mod_res["checks"]}["typst"]["detail"]
    assert "_typst-0.15.1-linux-x86_64" in mod_detail

    marker = archive.parent / "_typst-0.15.1-linux-x86_64" / ".sha256"
    marker.write_text("stale-digest\n", encoding="utf-8")
    proc_reextract, _ = _invoke(ctx, "doctor", {}, depth="quick")
    assert proc_reextract.returncode == 0
    assert marker.read_text(encoding="utf-8").strip() != "stale-digest"

    ctx_path_only = RunContext(
        tmp_path=tmp_path,
        capability="typst.document",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    proc_full, full_res = _invoke(ctx_path_only, "doctor", {}, depth="full")
    assert proc_full.returncode == 0, proc_full.stderr
    assert full_res is not None
    assert [c["name"] for c in full_res["checks"]] == ["imports", "typst", "compile"]
    assert all(c["ok"] for c in full_res["checks"])

    bare_dir = tmp_path / "bare"
    bare_dir.mkdir()
    _sdk2, bare_env = _setup_env(bare_dir, with_path_bin=False)
    bare_ctx = RunContext(
        tmp_path=bare_dir,
        capability="typst.document",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=bare_env,
    )
    proc_missing, _ = _invoke(bare_ctx, "run", {"main": "doc.typ", "name": "doc"})
    assert proc_missing.returncode != 0
    assert "facet pull typst" in proc_missing.stderr


def test_verify_fail_shut_for_corrupt_outputs(tmp_path: Path) -> None:
    _sdk_dir, env = _setup_env(tmp_path, with_path_bin=True)
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    bad_pdf = out_dir / "bad.pdf"
    bad_pdf.write_bytes(b"NOT A PDF")
    zero_pdf = out_dir / "zero.pdf"
    zero_pdf.write_bytes(b"%PDF-1.4\n%PAGES=0\n")
    bad_png = out_dir / "bad.png"
    bad_png.write_bytes(b"not-a-png")
    empty_svg = out_dir / "empty.svg"
    empty_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding="utf-8")
    malformed_svg = out_dir / "malformed.svg"
    malformed_svg.write_text("<svg><unclosed>", encoding="utf-8")
    wrong_root_svg = out_dir / "wrong.svg"
    wrong_root_svg.write_text("<g><rect width='10' height='10'/></g>", encoding="utf-8")
    unknown_ext = out_dir / "note.txt"
    unknown_ext.write_text("hello", encoding="utf-8")

    ctx = RunContext(
        tmp_path=tmp_path,
        capability="typst.document",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    bad_assets = [
        bad_pdf,
        zero_pdf,
        bad_png,
        empty_svg,
        malformed_svg,
        wrong_root_svg,
        unknown_ext,
    ]
    proc, res = _invoke(
        ctx,
        "verify",
        {"main": "doc.typ", "name": "doc"},
        assets=bad_assets,
    )
    assert proc.returncode == 0, proc.stderr
    assert res is not None
    assert len(res["assets"]) == len(bad_assets)
    assert all(verdict["passed"] is False for verdict in res["assets"])


def test_bundled_examples_execute_full_cycle(tmp_path: Path) -> None:
    _sdk_dir, env = _setup_env(tmp_path, with_path_bin=True)
    examples_dir = PACKAGE / "examples"
    env["STUB_PDF_PAGES"] = "2"
    env["FACET_HOME"] = str(tmp_path / "scratch-facet-home")
    log_file = tmp_path / "examples.log"
    env["STUB_TYPST_LOG"] = str(log_file)

    for stem in ("report", "plot", "slides"):
        spec = tomllib.loads((examples_dir / f"{stem}.toml").read_text(encoding="utf-8"))
        out_dir = tmp_path / f"out-{stem}"
        out_dir.mkdir()
        ctx = RunContext(
            tmp_path=tmp_path,
            capability=str(spec["capability"]),
            piece_dir=examples_dir,
            out_dir=out_dir,
            env=env,
        )
        proc_r, run_res = _invoke(ctx, "run", dict(spec["inputs"]))
        assert proc_r.returncode == 0, proc_r.stderr
        assert run_res is not None
        asset_path = out_dir / run_res["assets"][0]["file"]
        proc_v, ver_res = _invoke(ctx, "verify", dict(spec["inputs"]), assets=[asset_path])
        assert proc_v.returncode == 0, proc_v.stderr
        assert ver_res is not None and ver_res["assets"][0]["passed"] is True
        proc_p, _ = _invoke(ctx, "preview", dict(spec["inputs"]), assets=[asset_path])
        assert proc_p.returncode == 0, proc_p.stderr

    entries = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    scratch_prefix = str(tmp_path / "scratch-facet-home")
    assert all(entry["cache_path"].startswith(scratch_prefix) for entry in entries)


def test_run_fail_shut_on_compile_error_or_missing_output(tmp_path: Path) -> None:
    _sdk_dir, env = _setup_env(tmp_path, with_path_bin=True)
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    (piece_dir / "doc.typ").write_text("= Doc\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    env["STUB_COMPILE_FAIL"] = "1"
    ctx = RunContext(
        tmp_path=tmp_path,
        capability="typst.document",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    proc_fail, _ = _invoke(ctx, "run", {"main": "doc.typ", "name": "doc"})
    assert proc_fail.returncode != 0
    assert "typst compile failed" in proc_fail.stderr

    env.pop("STUB_COMPILE_FAIL")
    env["STUB_SKIP_OUTPUT"] = "1"
    ctx_plot = RunContext(
        tmp_path=tmp_path,
        capability="typst.plot",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    proc_skip, _ = _invoke(ctx_plot, "run", {"main": "doc.typ", "name": "plot", "format": "png"})
    assert proc_skip.returncode != 0
    assert "wrote no plot.png" in proc_skip.stderr
