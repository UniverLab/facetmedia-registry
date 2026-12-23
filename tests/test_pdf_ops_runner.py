"""End-to-end runner tests for packages/pdf-ops in its own environment.

The test drives ``runner.py`` as a subprocess of the package
environment's own python over a stub SDK, so the real pikepdf,
pypdfium2 and Pillow do the work: merge really concatenates, split
really selects, compress really rewrites, and rasterize really renders
PNGs. The committed fixtures are tiny blank PDFs beside the examples.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "pdf-ops"
RUNNER = PACKAGE / "runner.py"
EXAMPLES = PACKAGE / "examples"
PYTHON = PACKAGE / ".venv" / "bin" / "python"
IMAGE_SCHEMA = json.loads((ROOT / "schemas" / "preview" / "image.schema.json").read_text())

pytestmark = pytest.mark.skipif(
    not PYTHON.exists(), reason="sync the package env with `uv sync --project packages/pdf-ops`"
)

DOCUMENT_PREVIEW_KEYS = {"preview", "kind", "summary", "page_count", "pages"}
IMAGE_PREVIEW_KEYS = set(IMAGE_SCHEMA["required"])
#: The committed fixtures: a.pdf and b.pdf hold one page, doc.pdf holds two.
SINGLE_PAGE_COUNT = 1
DOUBLE_PAGE_COUNT = 2
#: "ALPHA BRAVO" searched as two words yields one box each; one rect yields one box.
TWO_TEXT_BOXES = 2
ONE_RECT_BOX = 1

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


def _invoke(
    tmp_path: Path,
    verb: str,
    *,
    capability: str = "",
    inputs: dict[str, Any] | None = None,
    assets: list[Path] | None = None,
    depth: str = "quick",
    stubs: dict[str, str] | None = None,
) -> dict[str, Any]:
    sdk_dir = tmp_path / "sdk"
    sdk_dir.mkdir(exist_ok=True)
    (sdk_dir / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    for name, body in (stubs or {}).items():
        (sdk_dir / name).write_text(body, encoding="utf-8")

    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    req_file = tmp_path / f"{verb}_input.json"
    res_file = tmp_path / f"{verb}_result.json"
    req_file.write_text(
        json.dumps(
            {
                "verb": verb,
                "capability": capability,
                "depth": depth,
                "inputs": inputs or {},
                "out_dir": str(out_dir),
                "piece_dir": str(EXAMPLES),
                "assets": [str(p) for p in (assets or [])],
            }
        ),
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(sdk_dir)
    proc = subprocess.run(
        [str(PYTHON), str(RUNNER), verb, "--input", str(req_file), "--result", str(res_file)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=300,
    )
    assert proc.returncode == 0, f"runner failed:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    return json.loads(res_file.read_text(encoding="utf-8"))


def _run_raw(
    tmp_path: Path, verb: str, capability: str, inputs: dict[str, Any], depth: str = "quick"
) -> subprocess.CompletedProcess[str]:
    sdk_dir = tmp_path / "sdk-raw"
    sdk_dir.mkdir(exist_ok=True)
    (sdk_dir / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    out_dir = tmp_path / "out-raw"
    out_dir.mkdir(exist_ok=True)
    req_file = tmp_path / "raw_input.json"
    res_file = tmp_path / "raw_result.json"
    req_file.write_text(
        json.dumps(
            {
                "verb": verb,
                "capability": capability,
                "depth": depth,
                "inputs": inputs,
                "out_dir": str(out_dir),
                "piece_dir": str(EXAMPLES),
                "assets": [],
            }
        ),
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(sdk_dir)
    return subprocess.run(
        [str(PYTHON), str(RUNNER), verb, "--input", str(req_file), "--result", str(res_file)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=300,
    )


def test_merge_combines_two_one_page_pdfs_in_order(tmp_path: Path) -> None:
    inputs = {"pdf": [{"path": "a.pdf"}, {"path": "b.pdf"}], "name": "merged-doc"}
    run_res = _invoke(tmp_path, "run", capability="pdf-ops.merge", inputs=inputs)
    asset = run_res["assets"][0]
    assert asset["kind"] == "document"
    assert asset["file"] == "merged-doc.pdf"
    assert asset["properties"]["page_count"] == DOUBLE_PAGE_COUNT
    out_file = tmp_path / "out" / asset["file"]
    assert out_file.is_file()

    ver_res = _invoke(
        tmp_path, "verify", capability="pdf-ops.merge", inputs=inputs, assets=[out_file]
    )
    assert ver_res["assets"][0]["passed"] is True
    assert ver_res["assets"][0]["metrics"]["expected_page_count"] == DOUBLE_PAGE_COUNT

    prev_res = _invoke(
        tmp_path, "preview", capability="pdf-ops.merge", inputs=inputs, assets=[out_file]
    )
    preview_data = json.loads((tmp_path / "out" / prev_res["assets"][0]["preview"]).read_text())
    assert set(preview_data) == DOCUMENT_PREVIEW_KEYS
    assert preview_data["kind"] == "document"
    assert preview_data["page_count"] == DOUBLE_PAGE_COUNT
    assert len(preview_data["pages"]) == DOUBLE_PAGE_COUNT


def test_split_extracts_the_selected_pages(tmp_path: Path) -> None:
    inputs = {"pdf": "doc.pdf", "pages": "2", "name": "split-doc"}
    run_res = _invoke(tmp_path, "run", capability="pdf-ops.split", inputs=inputs)
    asset = run_res["assets"][0]
    assert asset["file"] == "split-doc.pdf"
    assert asset["properties"]["page_count"] == SINGLE_PAGE_COUNT
    out_file = tmp_path / "out" / asset["file"]
    assert out_file.is_file()

    ver_res = _invoke(
        tmp_path, "verify", capability="pdf-ops.split", inputs=inputs, assets=[out_file]
    )
    assert ver_res["assets"][0]["passed"] is True
    assert ver_res["assets"][0]["metrics"] == {
        "page_count": SINGLE_PAGE_COUNT,
        "expected_page_count": SINGLE_PAGE_COUNT,
    }

    prev_res = _invoke(
        tmp_path, "preview", capability="pdf-ops.split", inputs=inputs, assets=[out_file]
    )
    preview_data = json.loads((tmp_path / "out" / prev_res["assets"][0]["preview"]).read_text())
    assert preview_data["kind"] == "document"
    assert preview_data["page_count"] == SINGLE_PAGE_COUNT


def test_verify_fails_when_the_selection_does_not_match(tmp_path: Path) -> None:
    inputs = {"pdf": "doc.pdf", "pages": "1", "name": "split-doc"}
    run_res = _invoke(tmp_path, "run", capability="pdf-ops.split", inputs=inputs)
    out_file = tmp_path / "out" / run_res["assets"][0]["file"]
    wrong = {"pdf": "doc.pdf", "pages": "1-2", "name": "split-doc"}
    ver_res = _invoke(
        tmp_path, "verify", capability="pdf-ops.split", inputs=wrong, assets=[out_file]
    )
    assert ver_res["assets"][0]["passed"] is False


def test_compress_keeps_the_page_count(tmp_path: Path) -> None:
    inputs = {"pdf": "doc.pdf", "name": "compressed-doc"}
    run_res = _invoke(tmp_path, "run", capability="pdf-ops.compress", inputs=inputs)
    asset = run_res["assets"][0]
    assert asset["file"] == "compressed-doc.pdf"
    out_file = tmp_path / "out" / asset["file"]
    assert out_file.is_file()
    assert out_file.stat().st_size > 0

    ver_res = _invoke(
        tmp_path, "verify", capability="pdf-ops.compress", inputs=inputs, assets=[out_file]
    )
    verdict = ver_res["assets"][0]
    assert verdict["passed"] is True
    assert verdict["metrics"]["page_count"] == DOUBLE_PAGE_COUNT
    assert verdict["metrics"]["expected_page_count"] == DOUBLE_PAGE_COUNT


def test_rasterize_renders_one_png_per_page(tmp_path: Path) -> None:
    inputs = {"pdf": "doc.pdf", "name": "doc-shots", "pages": "1-2", "dpi": 150}
    run_res = _invoke(tmp_path, "run", capability="pdf-ops.rasterize", inputs=inputs)
    assert len(run_res["assets"]) == DOUBLE_PAGE_COUNT
    assert [asset["file"] for asset in run_res["assets"]] == [
        "doc-shots-page-01.png",
        "doc-shots-page-02.png",
    ]
    out_files = [tmp_path / "out" / asset["file"] for asset in run_res["assets"]]
    assert all(path.is_file() for path in out_files)
    assert all(asset["properties"]["width"] > 0 for asset in run_res["assets"])
    assert all(asset["properties"]["height"] > 0 for asset in run_res["assets"])

    ver_res = _invoke(
        tmp_path, "verify", capability="pdf-ops.rasterize", inputs=inputs, assets=out_files
    )
    assert all(entry["passed"] for entry in ver_res["assets"])

    prev_res = _invoke(
        tmp_path, "preview", capability="pdf-ops.rasterize", inputs=inputs, assets=[out_files[0]]
    )
    preview_data = json.loads((tmp_path / "out" / prev_res["assets"][0]["preview"]).read_text())
    assert set(preview_data) == IMAGE_PREVIEW_KEYS
    assert preview_data["kind"] == "image"
    assert preview_data["width"] > 0
    assert preview_data["height"] > 0


def test_rasterize_defaults_to_every_page(tmp_path: Path) -> None:
    inputs = {"pdf": "doc.pdf", "name": "all-shots"}
    run_res = _invoke(tmp_path, "run", capability="pdf-ops.rasterize", inputs=inputs)
    assert len(run_res["assets"]) == DOUBLE_PAGE_COUNT


def test_bad_page_selections_fail_the_run(tmp_path: Path) -> None:
    for pages in ("0", "3", "2-1", "1,,2", "abc", "1-2-3", ""):
        done = _run_raw(
            tmp_path,
            "run",
            "pdf-ops.split",
            {"pdf": "doc.pdf", "pages": pages, "name": "bad-split"},
        )
        assert done.returncode != 0, pages
        assert "pages" in (done.stderr or ""), pages


def _run_pkg_python(code: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(PYTHON), "-c", code, *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def _make_text_pdf(path: Path, pages: int) -> None:
    code = """
from pikepdf import Dictionary, Name, Pdf
import sys
out = sys.argv[1]
pages = int(sys.argv[2])
pdf = Pdf.new()
for n in range(1, pages + 1):
    pdf.add_blank_page(page_size=(612, 792))
    page = pdf.pages[-1]
    font = pdf.make_indirect(
        Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica)
    )
    page.Resources = Dictionary(Font=Dictionary(F1=font))
    content = f"BT /F1 24 Tf 72 700 Td (Page {n} text) Tj ET".encode()
    page.Contents = pdf.make_stream(content)
pdf.save(out)
"""
    proc = _run_pkg_python(code, str(path), str(pages))
    assert proc.returncode == 0, proc.stderr


def _make_signature_png(path: Path) -> None:
    code = """
from PIL import Image
import sys
img = Image.new('RGBA', (100, 40), (20, 20, 20, 128))
img.save(sys.argv[1])
"""
    proc = _run_pkg_python(code, str(path))
    assert proc.returncode == 0, proc.stderr


def _page_texts(path: Path) -> list[str]:
    code = """
import json, sys, pypdfium2 as pdfium
doc = pdfium.PdfDocument(sys.argv[1])
texts = []
for i in range(len(doc)):
    page = doc[i]
    tp = page.get_textpage()
    texts.append(tp.get_text_range())
    tp.close()
    page.close()
doc.close()
print(json.dumps(texts))
"""
    proc = _run_pkg_python(code, str(path))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _page_stamp_marks(path: Path) -> list[dict[str, int]]:
    code = """
import json, sys
from pikepdf import Name, Pdf

def marks(node, seen, depth=0):
    # add_overlay nests the stamp as a Form XObject holding the image.
    if depth > 4:
        return (0, 0)
    try:
        xobjects = node.Resources.XObject
    except AttributeError:
        return (0, 0)
    found = masked = 0
    for key in xobjects.keys():
        entry = xobjects[key]
        try:
            handle = entry.objgen
        except AttributeError:
            handle = None
        if handle not in (None, (0, 0)):
            if handle in seen:
                continue
            seen.add(handle)
        try:
            subtype = entry.get(Name.Subtype)
        except AttributeError:
            continue
        if subtype == Name.Image:
            found += 1
            if Name.SMask in entry:
                masked += 1
        elif subtype == Name.Form:
            sub_found, sub_masked = marks(entry, seen, depth + 1)
            found += sub_found
            masked += sub_masked
    return (found, masked)

rows = []
with Pdf.open(sys.argv[1]) as pdf:
    for page in pdf.pages:
        found, masked = marks(page, set())
        rows.append({"images": found, "masked": masked})
print(json.dumps(rows))
"""
    proc = _run_pkg_python(code, str(path))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_sign_stamps_image_and_preserves_text(tmp_path: Path) -> None:
    page_count = 3
    signed_page = 2
    pdf_path = tmp_path / "three.pdf"
    sig_path = tmp_path / "signature.png"
    _make_text_pdf(pdf_path, page_count)
    _make_signature_png(sig_path)

    inputs = {
        "pdf": str(pdf_path),
        "signature": str(sig_path),
        "page": signed_page,
        "x": 72,
        "y": 72,
        "scale": 0.5,
        "name": "signed-doc",
    }
    run_res = _invoke(tmp_path, "run", capability="pdf-ops.sign", inputs=inputs)
    asset = run_res["assets"][0]
    assert asset["kind"] == "document"
    assert asset["file"] == "signed-doc.pdf"
    assert asset["properties"]["page_count"] == page_count
    assert asset["properties"]["signed_page"] == signed_page
    out_file = tmp_path / "out" / asset["file"]
    assert out_file.is_file()

    ver_res = _invoke(
        tmp_path, "verify", capability="pdf-ops.sign", inputs=inputs, assets=[out_file]
    )
    assert ver_res["assets"][0]["passed"] is True
    assert ver_res["assets"][0]["metrics"]["expected_page_count"] == page_count

    texts = _page_texts(out_file)
    assert len(texts) == page_count
    assert "Page 1 text" in texts[0]
    assert "Page 2 text" in texts[1]
    assert "Page 3 text" in texts[2]

    rows = _page_stamp_marks(out_file)
    assert len(rows) == page_count
    assert rows[signed_page - 1]["images"] >= 1
    assert rows[signed_page - 1]["masked"] >= 1
    assert all(
        row["images"] == 0 and row["masked"] == 0
        for index, row in enumerate(rows)
        if index != signed_page - 1
    )


def test_sign_rejects_coordinates_outside_page(tmp_path: Path) -> None:
    pdf_path = tmp_path / "three.pdf"
    sig_path = tmp_path / "signature.png"
    _make_text_pdf(pdf_path, 1)
    _make_signature_png(sig_path)

    done = _run_raw(
        tmp_path,
        "run",
        "pdf-ops.sign",
        {
            "pdf": str(pdf_path),
            "signature": str(sig_path),
            "page": 1,
            "x": 72,
            "y": 900,
            "scale": 0.5,
            "name": "bad-sign",
        },
    )
    assert done.returncode != 0
    combined = (done.stderr or "") + (done.stdout or "")
    assert "outside the page" in combined.lower() or "invalid_input" in combined.lower()


def test_sign_rejects_unreadable_signature(tmp_path: Path) -> None:
    pdf_path = tmp_path / "three.pdf"
    bad_sig = tmp_path / "not-an-image.txt"
    _make_text_pdf(pdf_path, 1)
    bad_sig.write_text("this is not an image", encoding="utf-8")

    done = _run_raw(
        tmp_path,
        "run",
        "pdf-ops.sign",
        {
            "pdf": str(pdf_path),
            "signature": str(bad_sig),
            "page": 1,
            "x": 72,
            "y": 72,
            "scale": 0.5,
            "name": "bad-sign",
        },
    )
    assert done.returncode != 0
    combined = (done.stderr or "") + (done.stdout or "")
    assert "not readable" in combined.lower() or "invalid_input" in combined.lower()


def test_sign_rejects_bad_page_and_scale(tmp_path: Path) -> None:
    pdf_path = tmp_path / "three.pdf"
    sig_path = tmp_path / "signature.png"
    _make_text_pdf(pdf_path, 1)
    _make_signature_png(sig_path)

    base = {
        "pdf": str(pdf_path),
        "signature": str(sig_path),
        "x": 72,
        "y": 72,
        "name": "bad-sign",
    }
    cases = [
        {**base, "page": 2, "scale": 0.5},
        {**base, "page": 0, "scale": 0.5},
        {**base, "page": 1, "scale": 0},
        {**base, "page": 1, "scale": -1},
    ]
    for inputs in cases:
        done = _run_raw(tmp_path, "run", "pdf-ops.sign", inputs)
        assert done.returncode != 0, inputs
        combined = (done.stderr or "") + (done.stdout or "")
        assert "page" in combined.lower() or "scale" in combined.lower(), inputs


def test_doctor_proves_the_imports_and_the_roundtrip(tmp_path: Path) -> None:
    quick = _invoke(tmp_path, "doctor", capability="pdf-ops.merge", depth="quick")
    assert {check["name"] for check in quick["checks"]} == {
        "pikepdf",
        "pypdfium2",
        "PIL",
        "rapidocr_onnxruntime",
    }
    assert all(check["ok"] for check in quick["checks"])

    full = _invoke(tmp_path, "doctor", capability="pdf-ops.merge", depth="full")
    assert all(check["ok"] for check in full["checks"])
    assert len(full["checks"]) == len(quick["checks"]) + 1


#: Stand-in for rapidocr_onnxruntime: fixed word boxes per page, no model download.
RAPIDOCR_STUB = """
class RapidOCR:
    def __init__(self, *args, **kwargs):
        pass

    def __call__(self, img_content, **kwargs):
        name = str(img_content)
        if "page-02" in name:
            words = ["meadow", "compass"]
        else:
            words = ["harbor", "lantern"]
        entries = []
        x = 200.0
        for word in words:
            x1 = x + len(word) * 40.0
            quad = [[x, 200.0], [x1, 200.0], [x1, 280.0], [x, 280.0]]
            entries.append([quad, word, 0.99, [quad], [word], [0.99]])
            x = x1 + 40.0
        return entries, [0.01]
"""


def _ocr_inputs() -> dict[str, Any]:
    return {"pdf": "ocr-2p.pdf", "lang": "eng", "name": "ocr-doc"}


def test_ocr_embeds_searchable_text(tmp_path: Path) -> None:
    inputs = _ocr_inputs()
    stubs = {"rapidocr_onnxruntime.py": RAPIDOCR_STUB}
    run_res = _invoke(tmp_path, "run", capability="pdf-ops.ocr", inputs=inputs, stubs=stubs)
    asset = run_res["assets"][0]
    assert asset["kind"] == "document"
    assert asset["file"] == "ocr-doc.pdf"
    assert asset["properties"]["page_count"] == DOUBLE_PAGE_COUNT
    out_file = tmp_path / "out" / asset["file"]
    assert out_file.is_file()

    texts = _page_texts(out_file)
    assert len(texts) == DOUBLE_PAGE_COUNT
    assert "harbor" in texts[0]
    assert "lantern" in texts[0]
    assert "meadow" in texts[1]
    assert "compass" in texts[1]

    ver_res = _invoke(
        tmp_path, "verify", capability="pdf-ops.ocr", inputs=inputs, assets=[out_file]
    )
    assert ver_res["assets"][0]["passed"] is True
    assert ver_res["assets"][0]["metrics"]["page_count"] == DOUBLE_PAGE_COUNT

    prev_res = _invoke(
        tmp_path, "preview", capability="pdf-ops.ocr", inputs=inputs, assets=[out_file]
    )
    preview_data = json.loads((tmp_path / "out" / prev_res["assets"][0]["preview"]).read_text())
    assert preview_data["kind"] == "document"
    assert preview_data["page_count"] == DOUBLE_PAGE_COUNT


def test_ocr_bad_lang_fails(tmp_path: Path) -> None:
    done = _run_raw(
        tmp_path,
        "run",
        "pdf-ops.ocr",
        {"pdf": "ocr-2p.pdf", "lang": "fra", "name": "bad-ocr"},
    )
    assert done.returncode != 0
    combined = (done.stderr or "") + (done.stdout or "")
    assert "lang" in combined.lower() or "invalid_input" in combined.lower()


def _text_pdf(path: Path) -> None:
    code = """
from pikepdf import Dictionary, Name, Pdf
import sys
pdf = Pdf.new()
pdf.add_blank_page(page_size=(612, 792))
page = pdf.pages[-1]
font = pdf.make_indirect(
    Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica)
)
page.Resources = Dictionary(Font=Dictionary(F1=font))
content = b"BT /F1 24 Tf 72 700 Td (ALPHA BRAVO) Tj ET"
page.Contents = pdf.make_stream(content)
pdf.save(sys.argv[1])
"""
    proc = _run_pkg_python(code, str(path))
    assert proc.returncode == 0, proc.stderr


def test_redact_removes_two_texts(tmp_path: Path) -> None:
    pdf_path = tmp_path / "secret.pdf"
    _text_pdf(pdf_path)
    inputs = {"pdf": str(pdf_path), "texts": ["ALPHA", "BRAVO"], "name": "redacted-doc"}
    run_res = _invoke(tmp_path, "run", capability="pdf-ops.redact", inputs=inputs)
    asset = run_res["assets"][0]
    assert asset["kind"] == "document"
    assert asset["file"] == "redacted-doc.pdf"
    assert asset["properties"]["page_count"] == SINGLE_PAGE_COUNT
    assert asset["properties"]["redacted_boxes"] == TWO_TEXT_BOXES
    assert asset["properties"]["unmatched"] == []
    out_file = tmp_path / "out" / asset["file"]
    assert out_file.is_file()

    texts = _page_texts(out_file)
    assert len(texts) == SINGLE_PAGE_COUNT
    assert "ALPHA" not in texts[0]
    assert "BRAVO" not in texts[0]
    raw = out_file.read_bytes()
    assert b"ALPHA" not in raw
    assert b"BRAVO" not in raw

    ver_res = _invoke(
        tmp_path, "verify", capability="pdf-ops.redact", inputs=inputs, assets=[out_file]
    )
    assert ver_res["assets"][0]["passed"] is True

    prev_res = _invoke(
        tmp_path, "preview", capability="pdf-ops.redact", inputs=inputs, assets=[out_file]
    )
    preview_data = json.loads((tmp_path / "out" / prev_res["assets"][0]["preview"]).read_text())
    assert preview_data["kind"] == "document"
    assert preview_data["page_count"] == SINGLE_PAGE_COUNT


def test_redact_unmatched_warns(tmp_path: Path) -> None:
    pdf_path = tmp_path / "secret.pdf"
    _text_pdf(pdf_path)
    inputs = {"pdf": str(pdf_path), "texts": ["NOEXISTE"], "name": "redacted-doc"}
    run_res = _invoke(tmp_path, "run", capability="pdf-ops.redact", inputs=inputs)
    asset = run_res["assets"][0]
    assert asset["properties"]["page_count"] == SINGLE_PAGE_COUNT
    assert asset["properties"]["unmatched"] == ["NOEXISTE"]
    out_file = tmp_path / "out" / asset["file"]
    assert out_file.is_file()

    ver_res = _invoke(
        tmp_path, "verify", capability="pdf-ops.redact", inputs=inputs, assets=[out_file]
    )
    assert ver_res["assets"][0]["passed"] is True


def test_redact_rect_region(tmp_path: Path) -> None:
    pdf_path = tmp_path / "secret.pdf"
    _text_pdf(pdf_path)
    rect = {"page": 1, "x": 70, "y": 695, "w": 85, "h": 25}
    inputs = {"pdf": str(pdf_path), "rects": [rect], "name": "redacted-doc"}
    run_res = _invoke(tmp_path, "run", capability="pdf-ops.redact", inputs=inputs)
    asset = run_res["assets"][0]
    assert asset["properties"]["page_count"] == SINGLE_PAGE_COUNT
    assert asset["properties"]["redacted_boxes"] == ONE_RECT_BOX
    out_file = tmp_path / "out" / asset["file"]
    assert out_file.is_file()

    texts = _page_texts(out_file)
    assert "ALPHA" not in texts[0]
    assert b"ALPHA" not in out_file.read_bytes()

    ver_res = _invoke(
        tmp_path, "verify", capability="pdf-ops.redact", inputs=inputs, assets=[out_file]
    )
    assert ver_res["assets"][0]["passed"] is True


def test_redact_needs_texts_or_rects(tmp_path: Path) -> None:
    pdf_path = tmp_path / "secret.pdf"
    _text_pdf(pdf_path)
    done = _run_raw(
        tmp_path,
        "run",
        "pdf-ops.redact",
        {"pdf": str(pdf_path), "name": "bad-redact"},
    )
    assert done.returncode != 0
    combined = (done.stderr or "") + (done.stdout or "")
    assert "texts" in combined.lower() or "invalid_input" in combined.lower()
