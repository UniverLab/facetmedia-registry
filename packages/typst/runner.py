"""The typst package runner: deterministic PDFs, Lilaq plots, and Touying slides.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull): ``run`` stages the ``.typ`` source and its siblings and
compiles PDF, PNG or SVG via the pinned Typst 0.15.1 binary (no Chromium);
``verify`` opens PDFs with ``pypdfium2`` (requiring at least one page), PNGs
with Pillow, and SVGs with ``ElementTree``; ``preview`` renders per-page
``preview/page-NN.png`` rasters for ``document`` and ``slides`` (carrying
ordered speaker notes) or writes ``image.schema.json`` previews for ``plot``;
``doctor`` checks imports and ``typst --version`` quickly, and compiles a
one-page PDF at ``full`` depth.
"""

from __future__ import annotations

import importlib
import json
import re
import shutil
import sys
import tempfile
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))

import typst_bin
from facet_runner_sdk import Request, Runner

runner = Runner()

CAP_DOCUMENT = "typst.document"
CAP_PLOT = "typst.plot"
CAP_SLIDES = "typst.slides"
ENGINE_VERSION = "0.15.1"
TOOL = {"name": "Typst", "version": ENGINE_VERSION}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_FLOAT_PREFIX = re.compile(r"^[0-9]+(?:\.[0-9]+)?")
DEFAULT_PPI = 144
PPI_MIN = 72
PPI_MAX = 600
PREVIEW_DIR = "preview"
SUMMARY_MAX = 160
DEFAULT_SVG_WIDTH = 800
DEFAULT_SVG_HEIGHT = 600
VIEWBOX_PARTS = 4
MIME = {
    "pdf": "application/pdf",
    "png": "image/png",
    "svg": "image/svg+xml",
}
_SVG_PRIMITIVES = frozenset(
    {
        "rect",
        "circle",
        "ellipse",
        "line",
        "polyline",
        "polygon",
        "path",
        "text",
        "image",
        "use",
    }
)


def _pypdfium2() -> Any:
    """Lazily import pypdfium2 so doctor reports broken environments cleanly."""
    return importlib.import_module("pypdfium2")


def _pil_image() -> Any:
    """Lazily import PIL.Image so doctor reports broken environments cleanly."""
    return importlib.import_module("PIL.Image")


def _manifest_version() -> str:
    """Manifest version string for metadata when needed."""
    data = tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))
    return str(data.get("version", "0.1.0"))


def _required_str(inputs: Mapping[str, Any], key: str) -> str:
    """Read a required non-empty string input."""
    value = inputs.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key}: required")
    return value


def _checked_name(inputs: Mapping[str, Any]) -> str:
    """Validate asset base ``name`` against the manifest pattern."""
    value = _required_str(inputs, "name")
    if not NAME_RE.fullmatch(value):
        raise ValueError(f"name: {value!r} must match {NAME_RE.pattern}")
    return value


def _checked_ppi(inputs: Mapping[str, Any]) -> int:
    """Validate rasterization ``ppi`` within manifest bounds."""
    raw = inputs.get("ppi", DEFAULT_PPI)
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueError(f"ppi: expected integer, got {raw!r}")
    if not PPI_MIN <= raw <= PPI_MAX:
        raise ValueError(f"ppi: {raw} outside {PPI_MIN}..{PPI_MAX}")
    return raw


def _checked_format(inputs: Mapping[str, Any]) -> str:
    """Validate plot ``format`` enum."""
    raw = inputs.get("format", "png")
    if raw not in ("png", "svg"):
        raise ValueError(f"format: must be 'png' or 'svg', got {raw!r}")
    return str(raw)


def _resolve_main(req: Request, inputs: Mapping[str, Any]) -> Path:
    """Resolve ``main`` relative to ``req.piece_dir`` and ensure it exists."""
    raw = _required_str(inputs, "main")
    candidate = Path(raw)
    resolved = candidate if candidate.is_absolute() else req.piece_dir / candidate
    if not resolved.is_file():
        raise ValueError(f"main: {raw} is not a file beside the piece")
    return resolved


def _note_entry(item: Any, index: int, seen: set[int], max_page: int | None) -> dict[str, Any]:
    """Validate one ``{page, text}`` note row."""
    label = f"notes[{index}]"
    if not isinstance(item, Mapping):
        raise ValueError(f"{label}: expected a {{page, text}} table")
    page = item.get("page")
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise ValueError(f"{label}.page: must be an integer >= 1")
    if page in seen:
        raise ValueError(f"{label}.page: {page} is repeated")
    if max_page is not None and page > max_page:
        raise ValueError(f"{label}.page: {page} exceeds deck page count {max_page}")
    seen.add(page)
    raw_text = item.get("text")
    text = raw_text.strip() if isinstance(raw_text, str) else ""
    if not text:
        raise ValueError(f"{label}.text: must be a non-empty string")
    return {"page": page, "text": text}


def _normalize_notes(inputs: Mapping[str, Any], max_page: int | None) -> list[dict[str, Any]]:
    """Validate optional slide notes and return them sorted by ``page``."""
    raw = inputs.get("notes")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("notes: expected a list of {page, text} tables")
    seen: set[int] = set()
    notes = [_note_entry(item, idx, seen, max_page) for idx, item in enumerate(raw)]
    notes.sort(key=lambda note: int(note["page"]))
    return notes


def _pdf_page_count(path: Path) -> int:
    """Count pages of ``path`` using ``pypdfium2``."""
    pdfium = _pypdfium2()
    doc = pdfium.PdfDocument(str(path))
    try:
        return int(len(doc))
    finally:
        doc.close()


def _image_size(path: Path) -> tuple[int, int]:
    """Open and fully decode a PNG with Pillow, returning ``(width, height)``."""
    image_mod = _pil_image()
    with image_mod.open(path) as img:
        img.load()
        width, height = img.size
    return int(width), int(height)


def _compile_args(fmt: str, ppi: int, staged_main: Path, out_file: Path) -> list[str]:
    """Build ``typst compile`` arguments for pdf, png, or svg."""
    args = ["compile", "--root", str(staged_main.parent)]
    if fmt == "png":
        args.extend(["--format", "png", "--ppi", str(ppi)])
    elif fmt == "svg":
        args.extend(["--format", "svg"])
    args.extend([staged_main.name, out_file.name])
    return args


def _compile_asset(
    binary: Path,
    main: Path,
    out_dir: Path,
    out_name: str,
    fmt: str,
    ppi: int,
) -> Path:
    """Stage sources, invoke ``typst compile``, and copy output to ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / out_name
    with typst_bin.stage_sources(main, out_dir) as (stage, staged_main):
        staged_out = stage / out_name
        staged_out.unlink(missing_ok=True)
        args = _compile_args(fmt, ppi, staged_main, staged_out)
        done = typst_bin.run_typst(binary, args, stage)
        if done.returncode != 0:
            tail = typst_bin.tail_lines(f"{done.stdout}{done.stderr}")
            raise RuntimeError(f"typst compile failed (exited {done.returncode}):\n{tail}")
        if not staged_out.is_file():
            raise RuntimeError(f"typst compile wrote no {out_name} in the stage")
        shutil.copy2(staged_out, target)
    return target


def _asset_record(
    *,
    file: str,
    name: str,
    kind: str,
    mime: str,
    properties: Mapping[str, Any],
    params: Mapping[str, Any],
    main: Path,
) -> dict[str, Any]:
    """Construct one asset record matching the runner protocol."""
    return {
        "file": file,
        "name": name,
        "kind": kind,
        "mime": mime,
        "properties": dict(properties),
        "params": dict(params),
        "seed": None,
        "inputs": [str(main)],
    }


def _run_document_or_slides(req: Request, binary: Path, is_slides: bool) -> dict[str, Any]:
    """Compile a PDF for ``typst.document`` or ``typst.slides``."""
    inputs = dict(req.inputs)
    main = _resolve_main(req, inputs)
    name = _checked_name(inputs)
    _checked_ppi(inputs)
    if is_slides:
        _normalize_notes(inputs, None)
    target = _compile_asset(binary, main, req.out_dir, f"{name}.pdf", "pdf", DEFAULT_PPI)
    page_count = _pdf_page_count(target)
    if page_count < 1:
        raise RuntimeError(f"{target.name}: compiled PDF has no pages")
    properties: dict[str, Any] = {"page_count": page_count}
    if is_slides:
        notes = _normalize_notes(inputs, page_count)
        properties["notes"] = len(notes)
    record = _asset_record(
        file=target.name,
        name=name,
        kind="document",
        mime=MIME["pdf"],
        properties=properties,
        params=inputs,
        main=main,
    )
    return {"tool": dict(TOOL), "assets": [record]}


def _run_plot(req: Request, binary: Path) -> dict[str, Any]:
    """Compile a single-page PNG or SVG plot for ``typst.plot``."""
    inputs = dict(req.inputs)
    main = _resolve_main(req, inputs)
    name = _checked_name(inputs)
    fmt = _checked_format(inputs)
    ppi = _checked_ppi(inputs)
    target = _compile_asset(binary, main, req.out_dir, f"{name}.{fmt}", fmt, ppi)
    if fmt == "png":
        width, height = _image_size(target)
        properties: dict[str, Any] = {"width": width, "height": height}
    else:
        width, height = _svg_dimensions(target)
        properties = {"bytes": target.stat().st_size, "width": width, "height": height}
    record = _asset_record(
        file=target.name,
        name=name,
        kind="image",
        mime=MIME[fmt],
        properties=properties,
        params=inputs,
        main=main,
    )
    return {"tool": dict(TOOL), "assets": [record]}


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    """Compile the piece's ``.typ`` source into a PDF, PNG, or SVG asset."""
    if req.capability not in (CAP_DOCUMENT, CAP_PLOT, CAP_SLIDES):
        raise ValueError(f"unknown capability: {req.capability}")
    binary = typst_bin.resolve_binary(req)
    if req.capability == CAP_PLOT:
        return _run_plot(req, binary)
    return _run_document_or_slides(req, binary, is_slides=req.capability == CAP_SLIDES)


def _local(tag: str) -> str:
    """XML tag without namespace."""
    return tag.rsplit("}", 1)[-1]


def _leading_float(raw: Any) -> float | None:
    """Extract leading numeric prefix from an SVG dimension attribute."""
    if not isinstance(raw, str):
        return None
    match = _FLOAT_PREFIX.match(raw.strip())
    return float(match.group(0)) if match else None


def _svg_dimensions(path: Path) -> tuple[int, int]:
    """Read positive integer ``(width, height)`` from an SVG root or viewBox."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return DEFAULT_SVG_WIDTH, DEFAULT_SVG_HEIGHT
    width = _leading_float(root.get("width"))
    height = _leading_float(root.get("height"))
    if width and height and width > 0 and height > 0:
        return max(1, round(width)), max(1, round(height))
    viewbox = (root.get("viewBox") or "").replace(",", " ").split()
    if len(viewbox) == VIEWBOX_PARTS:
        vb_w = _leading_float(viewbox[2])
        vb_h = _leading_float(viewbox[3])
        if vb_w and vb_h and vb_w > 0 and vb_h > 0:
            return max(1, round(vb_w)), max(1, round(vb_h))
    return DEFAULT_SVG_WIDTH, DEFAULT_SVG_HEIGHT


def _verify_pdf(path: Path, inputs: Mapping[str, Any], is_slides: bool) -> dict[str, Any]:
    """Verify a PDF has at least one page via ``pypdfium2`` (and valid slide notes)."""
    thresholds: dict[str, Any] = {"page_count_min": 1}
    try:
        page_count = _pdf_page_count(path)
    except Exception as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": thresholds,
            "verifier": "pypdfium2",
        }
    metrics: dict[str, Any] = {"page_count": page_count}
    passed = page_count >= 1
    if passed and is_slides:
        try:
            notes = _normalize_notes(inputs, page_count)
            metrics["notes"] = len(notes)
        except ValueError as exc:
            passed = False
            metrics["error"] = str(exc)
    return {
        "file": path.name,
        "passed": passed,
        "metrics": metrics,
        "thresholds": thresholds,
        "verifier": "pypdfium2",
    }


def _verify_png(path: Path) -> dict[str, Any]:
    """Verify a PNG decodes with Pillow and has positive dimensions."""
    try:
        width, height = _image_size(path)
    except Exception as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": {"width_min": 1, "height_min": 1},
            "verifier": "pillow",
        }
    return {
        "file": path.name,
        "passed": width > 0 and height > 0,
        "metrics": {"width": width, "height": height},
        "thresholds": {"width_min": 1, "height_min": 1},
        "verifier": "pillow",
    }


def _verify_svg(path: Path) -> dict[str, Any]:
    """Verify an SVG parses cleanly, has an ``<svg>`` root, and contains primitives."""
    thresholds = {"primitives_min": 1}
    try:
        root = ET.parse(path).getroot()
        primitives = sum(1 for elem in root.iter() if _local(elem.tag) in _SVG_PRIMITIVES)
    except (OSError, ValueError, ET.ParseError) as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": thresholds,
            "verifier": "svg-etree",
        }
    size = path.stat().st_size
    passed = _local(root.tag) == "svg" and size > 0 and primitives > 0
    return {
        "file": path.name,
        "passed": passed,
        "metrics": {"primitives": primitives, "bytes": size},
        "thresholds": thresholds,
        "verifier": "svg-etree",
    }


def _verify_one(path: Path, req: Request) -> dict[str, Any]:
    """Dispatch verification by asset extension."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _verify_pdf(path, dict(req.inputs), is_slides=req.capability == CAP_SLIDES)
    if suffix == ".png":
        return _verify_png(path)
    if suffix == ".svg":
        return _verify_svg(path)
    return {
        "file": path.name,
        "passed": False,
        "metrics": {"error": f"unknown extension {path.suffix!r}"},
        "thresholds": {},
        "verifier": "typst",
    }


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    """Verify every produced asset without touching ``.typ`` sources."""
    return {"assets": [_verify_one(Path(path), req) for path in req.assets]}


def _render_pdf_pages(pdf_path: Path, preview_dir: Path, ppi: int) -> list[str]:
    """Rasterize every page of ``pdf_path`` into ``preview/page-NN.png``."""
    if preview_dir.exists():
        shutil.rmtree(preview_dir)
    preview_dir.mkdir(parents=True, exist_ok=True)
    pdfium = _pypdfium2()
    doc = pdfium.PdfDocument(str(pdf_path))
    names: list[str] = []
    try:
        for index in range(len(doc)):
            page = doc[index]
            try:
                bitmap = page.render(scale=ppi / 72.0)
                image = bitmap.to_pil()
                name = f"page-{index + 1:02d}.png"
                image.save(preview_dir / name)
                names.append(f"{PREVIEW_DIR}/{name}")
            finally:
                page.close()
    finally:
        doc.close()
    if not names:
        raise RuntimeError(f"{pdf_path.name}: PDF has no pages to preview")
    return names


def _preview_document(req: Request, path: Path, is_slides: bool) -> dict[str, Any]:
    """Render page PNGs and write document or slides preview JSON."""
    inputs = dict(req.inputs)
    ppi = _checked_ppi(inputs)
    pages = _render_pdf_pages(path, req.out_dir / PREVIEW_DIR, ppi)
    count = len(pages)
    plural = "" if count == 1 else "s"
    data: dict[str, Any] = {
        "preview": 1,
        "kind": "document",
        "summary": f"{path.name} · {count} page{plural}"[:SUMMARY_MAX],
        "page_count": count,
        "pages": pages,
    }
    if is_slides:
        data["notes"] = _normalize_notes(inputs, count)
    preview_name = f"{path.name}.preview.json"
    (req.out_dir / preview_name).write_text(
        json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return {"file": path.name, "preview": preview_name, "images": []}


def _preview_name(stem: str) -> str:
    """Normalize a stem into ``^[a-z0-9][a-z0-9-]*$`` for image previews."""
    cleaned = re.sub(r"[^a-z0-9-]+", "-", stem.lower()).strip("-")
    return cleaned or "plot"


def _preview_image(req: Request, path: Path) -> dict[str, Any]:
    """Write ``image.schema.json`` preview metadata for ``typst.plot``."""
    inputs = dict(req.inputs)
    fmt = path.suffix.lower().lstrip(".") or _checked_format(inputs)
    width, height = _image_size(path) if fmt == "png" else _svg_dimensions(path)
    name = _preview_name(str(inputs.get("name") or path.stem))
    main_label = Path(str(inputs.get("main") or path.name)).name
    data = {
        "preview": 1,
        "kind": "image",
        "summary": f"{name} · {width}×{height}"[:SUMMARY_MAX],
        "name": name,
        "prompt": f"typst.plot: {main_label} ({fmt})",
        "seed": 0,
        "width": width,
        "height": height,
    }
    preview_name = f"{path.name}.preview.json"
    (req.out_dir / preview_name).write_text(
        json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return {"file": path.name, "preview": preview_name, "images": []}


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    """Write ``<asset>.preview.json`` and page rasters for every asset."""
    req.out_dir.mkdir(parents=True, exist_ok=True)
    if req.capability == CAP_PLOT:
        return {"assets": [_preview_image(req, Path(path)) for path in req.assets]}
    if req.capability in (CAP_DOCUMENT, CAP_SLIDES):
        is_slides = req.capability == CAP_SLIDES
        return {"assets": [_preview_document(req, Path(path), is_slides) for path in req.assets]}
    raise ValueError(f"unknown capability: {req.capability}")


def _doctor_check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """Construct one doctor check entry."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _check_imports() -> dict[str, Any]:
    """Verify ``pypdfium2`` and ``PIL.Image`` import cleanly."""
    try:
        pdfium = _pypdfium2()
        pil = _pil_image()
    except ImportError as exc:
        return _doctor_check("imports", False, str(exc), typst_bin.FIX_HINT)
    pdfium_ver = getattr(pdfium, "__version__", "installed")
    pil_ver = getattr(pil, "__version__", "installed")
    return _doctor_check("imports", True, f"pypdfium2 {pdfium_ver}, pillow {pil_ver}")


def _check_binary(req: Request) -> tuple[dict[str, Any], Path | None]:
    """Resolve Typst and verify ``typst --version`` succeeds."""
    try:
        binary = typst_bin.resolve_binary(req)
        done = typst_bin.run_typst(
            binary,
            ["--version"],
            Path.cwd(),
            timeout_s=typst_bin.PROBE_TIMEOUT_S,
        )
    except RuntimeError as exc:
        return _doctor_check("typst", False, str(exc), typst_bin.FIX_HINT), None
    if done.returncode != 0:
        tail = typst_bin.tail_lines(f"{done.stdout}{done.stderr}")
        return (
            _doctor_check(
                "typst",
                False,
                f"typst --version exited {done.returncode}: {tail}",
                typst_bin.FIX_HINT,
            ),
            None,
        )
    line = (
        (done.stdout or done.stderr).strip().splitlines()[0]
        if (done.stdout or done.stderr).strip()
        else "typst"
    )
    return _doctor_check("typst", True, f"{line} at {binary}"), binary


def _check_full_compile(binary: Path) -> dict[str, Any]:
    """Compile a minimal one-page Typst document and verify it has 1 page."""
    try:
        with tempfile.TemporaryDirectory(prefix="typst-doctor-") as folder:
            tmp = Path(folder)
            src = tmp / "doctor.typ"
            src.write_text("= Typst doctor\n\nDeterministic check.\n", encoding="utf-8")
            pdf = _compile_asset(binary, src, tmp / "out", "doctor.pdf", "pdf", DEFAULT_PPI)
            pages = _pdf_page_count(pdf)
    except Exception as exc:
        return _doctor_check("compile", False, str(exc), typst_bin.FIX_HINT)
    if pages != 1:
        return _doctor_check(
            "compile",
            False,
            f"expected 1 page from doctor compile, got {pages}",
            typst_bin.FIX_HINT,
        )
    return _doctor_check(
        "compile", True, f"1-page PDF compiled and verified ({_manifest_version()})"
    )


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    """Check Python imports and Typst binary; compile 1 page at ``full`` depth."""
    imports_check = _check_imports()
    binary_check, binary = _check_binary(req)
    checks = [imports_check, binary_check]
    if req.depth == "full" and imports_check["ok"] and binary is not None:
        checks.append(_check_full_compile(binary))
    return {"checks": checks}


runner.main()
