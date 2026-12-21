"""Word-level OCR and invisible text overlays for scanned PDFs.

``ocr_page_boxes`` runs the pinned ``rapidocr-onnxruntime`` model on one
rendered page PNG and returns one box per word in pixel coordinates
(top-left origin, as the image sees them). ``invisible_stream`` turns
those boxes into a PDF content stream that draws each word with
rendering mode 3 (invisible: selectable and extractable, never painted),
and ``overlay_page`` lays that stream over a page without touching the
scanned image underneath.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: The OCR language codes this package runs locally, as RapidOCR model codes.
SUPPORTED_LANGS = frozenset({"eng", "spa"})

#: A RapidOCR entry needs at least its quad and its text to parse.
MIN_ENTRY_FIELDS = 2

#: A word-level RapidOCR entry carries line box, text, score, quads and texts.
WORD_ENTRY_FIELDS = 5

#: One engine per language, built lazily so ``--help`` never loads onnxruntime.
_ENGINES: dict[str, Any] = {}

#: Rendering mode 3 paints no glyphs; the text stays selectable and extractable.
INVISIBLE_RENDER_MODE = 3

#: Boxes flatter than this (in points) carry no readable glyph; skip them.
MIN_BOX_HEIGHT_PT = 0.5


@dataclass(frozen=True)
class WordBox:
    """One OCR word with its axis-aligned box in pixels, top-left origin."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float


def check_lang(lang: object) -> str:
    """Return the OCR language code or fail with a runner-side invalid input."""
    if not isinstance(lang, str) or lang not in SUPPORTED_LANGS:
        known = ", ".join(sorted(SUPPORTED_LANGS))
        raise ValueError(f"ocr: lang {lang!r} is not supported (expected one of: {known})")
    return lang


def _rapidocr() -> Any:
    """Lazily import rapidocr_onnxruntime so doctor reports a broken environment."""
    return importlib.import_module("rapidocr_onnxruntime")


def _pikepdf() -> Any:
    """Lazily import pikepdf so doctor reports a broken environment."""
    return importlib.import_module("pikepdf")


def _engine_for(lang: str) -> Any:
    """Return the cached RapidOCR engine for a validated language code."""
    engine = _ENGINES.get(lang)
    if engine is None:
        engine = _rapidocr().RapidOCR()
        _ENGINES[lang] = engine
    return engine


def _quad_to_box(quad: Any) -> tuple[float, float, float, float]:
    """Collapse a four-corner OCR polygon to an axis-aligned pixel box."""
    xs = [float(point[0]) for point in quad]
    ys = [float(point[1]) for point in quad]
    return min(xs), min(ys), max(xs), max(ys)


def _word_entries(result: Any) -> list[WordBox]:
    """Parse one RapidOCR result page into word boxes, line fallback included."""
    boxes: list[WordBox] = []
    for entry in result or []:
        if not isinstance(entry, (list, tuple)) or len(entry) < MIN_ENTRY_FIELDS:
            continue
        words = _entry_words(entry)
        boxes.extend(words)
    return boxes


def _entry_words(entry: Any) -> list[WordBox]:
    """Parse one RapidOCR entry: word boxes when present, else the line box."""
    quad, text = entry[0], entry[1]
    if (
        len(entry) >= WORD_ENTRY_FIELDS
        and isinstance(entry[3], list)
        and isinstance(entry[4], list)
    ):
        return _word_level(entry[3], entry[4])
    if not isinstance(text, str) or not text.strip():
        return []
    x0, y0, x1, y1 = _quad_to_box(quad)
    return [WordBox(text=text, x0=x0, y0=y0, x1=x1, y1=y1)]


def _word_level(quads: list[Any], texts: list[Any]) -> list[WordBox]:
    """Pair word-level quads with their texts, dropping empties."""
    boxes: list[WordBox] = []
    for quad, text in zip(quads, texts, strict=False):
        if not isinstance(text, str) or not text.strip():
            continue
        x0, y0, x1, y1 = _quad_to_box(quad)
        boxes.append(WordBox(text=text, x0=x0, y0=y0, x1=x1, y1=y1))
    return boxes


def ocr_page_boxes(png: Path, lang: str) -> list[WordBox]:
    """Run local OCR on one rendered page PNG; return one box per word."""
    code = check_lang(lang)
    engine = _engine_for(code)
    result, _elapse = engine(str(png), return_word_box=True)
    if not result:
        return []
    return _word_entries(result)


def escape_pdf_text(text: str) -> str:
    """Escape a word for a PDF literal string (parentheses and backslash)."""
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _word_line(box: WordBox, scale_x: float, scale_y: float, page_h_pt: float) -> str | None:
    """Render one word as an invisible PDF text-showing operation, or skip it."""
    height_pt = (box.y1 - box.y0) * scale_y
    if height_pt < MIN_BOX_HEIGHT_PT or not box.text.strip():
        return None
    x_pt = box.x0 * scale_x
    y_pt = page_h_pt - box.y1 * scale_y
    size = max(height_pt, MIN_BOX_HEIGHT_PT)
    word = escape_pdf_text(box.text)
    mode = INVISIBLE_RENDER_MODE
    return f"BT /F1 {size:.2f} Tf {mode} Tr {x_pt:.2f} {y_pt:.2f} Td ({word}) Tj ET\n"


def invisible_stream(
    boxes: list[WordBox],
    width_px: float,
    height_px: float,
    page_width_pt: float,
    page_height_pt: float,
) -> bytes:
    """Build a content stream drawing each word invisibly at its box position."""
    if width_px <= 0 or height_px <= 0:
        raise ValueError("ocr: the rendered page has no pixels")
    scale_x = page_width_pt / width_px
    scale_y = page_height_pt / height_px
    lines = [
        line
        for box in boxes
        if (line := _word_line(box, scale_x, scale_y, page_height_pt)) is not None
    ]
    return "".join(lines).encode("latin-1", errors="replace")


def _is_helvetica(font: Any) -> bool:
    """Whether a page's own /F1 font already is the plain Helvetica used here."""
    pikepdf = _pikepdf()

    try:
        return font.Subtype == pikepdf.Name.Type1 and font.BaseFont == pikepdf.Name.Helvetica
    except Exception:
        return False


def _font_resource(pdf: Any, target: Any) -> None:
    """Register the Helvetica font for the invisible text on the page itself."""
    pikepdf = _pikepdf()

    if pikepdf.Name.Resources not in target:
        target.Resources = pikepdf.Dictionary()
    resources = target.Resources
    if pikepdf.Name.Font not in resources:
        resources.Font = pikepdf.Dictionary()
    fonts = resources.Font
    if pikepdf.Name.F1 not in fonts or _is_helvetica(fonts.F1):
        fonts.F1 = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Font,
                Subtype=pikepdf.Name.Type1,
                BaseFont=pikepdf.Name.Helvetica,
            )
        )


def _contents_bytes(target: Any) -> bytes:
    """The page's current content bytes, whatever shape Contents takes."""
    pikepdf = _pikepdf()

    if pikepdf.Name.Contents not in target:
        return b""
    contents = target.Contents
    if isinstance(contents, pikepdf.Array):
        return b"".join(bytes(part.read_bytes()) for part in contents)
    return bytes(contents.read_bytes())


def overlay_page(pdf: Any, index: int, stream: bytes) -> None:
    """Append the invisible-text stream to one page; the image stays untouched."""
    target = pdf.pages[index]
    _font_resource(pdf, target)
    target.Contents = pdf.make_stream(_contents_bytes(target) + b"\n" + stream)
