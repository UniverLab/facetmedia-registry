"""Irreversible text and region redaction for the pdf-ops runner.

Redacted pages are rasterized and their content streams are replaced
with a single full-page image, so the burned text survives neither
extraction nor a raw byte search of the file. A black overlay alone
would leave the text in the stream, which is why the page is rebuilt.
"""

from __future__ import annotations

import importlib
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

#: A text box in PDF points: left, bottom, right, top.
Box = tuple[float, float, float, float]
#: Redaction boxes grouped by 0-based page index.
PageBoxes = dict[int, list[Box]]
#: Fill colour painted over every redaction box before the page is rebuilt.
REDACT_FILL = (0, 0, 0)
#: A region with no area burns nothing, so it is rejected.
MIN_SIZE = 0


def checked_texts(raw: object) -> list[str]:
    """The texts list, each entry a non-empty string."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("redact: texts must be an array of strings")
    texts: list[str] = []
    for entry in raw:
        if not isinstance(entry, str) or not entry:
            raise ValueError("redact: every texts entry must be a non-empty string")
        texts.append(entry)
    return texts


def checked_rects(raw: object) -> list[Mapping[str, Any]]:
    """The rects list, each entry a region table."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("redact: rects must be an array of tables")
    rects: list[Mapping[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, Mapping):
            raise ValueError("redact: every rects entry must be a table")
        rects.append(entry)
    return rects


def _finite_number(value: object, field: str) -> float:
    """One finite rect coordinate or a clear error."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"redact: rect {field} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"redact: rect {field} must be a finite number")
    return number


def _checked_page(value: object, page_count: int) -> int:
    """One 1-based rect page into a 0-based index, range-checked."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("redact: rect page must be an integer")
    if value < 1 or value > page_count:
        raise ValueError(f"redact: rect page {value} is outside 1-{page_count}")
    return value - 1


def parse_rects(raw: object, page_count: int) -> PageBoxes:
    """Validate rect tables into boxes grouped by 0-based page index."""
    grouped: PageBoxes = {}
    for entry in checked_rects(raw):
        index = _checked_page(entry.get("page"), page_count)
        x = _finite_number(entry.get("x"), "x")
        y = _finite_number(entry.get("y"), "y")
        width = _finite_number(entry.get("w"), "w")
        height = _finite_number(entry.get("h"), "h")
        if width <= MIN_SIZE or height <= MIN_SIZE:
            raise ValueError("redact: rect w and h must be greater than 0")
        grouped.setdefault(index, []).append((x, y, x + width, y + height))
    return grouped


def find_text_boxes(doc: Any, index: int, text: str) -> list[Box]:
    """Every box of ``text`` on one page, in PDF points, case-sensitive."""
    page = doc[index]
    try:
        textpage = page.get_textpage()
        try:
            searcher = textpage.search(text, match_case=True)
            try:
                return _collect_matches(textpage, searcher)
            finally:
                searcher.close()
        finally:
            textpage.close()
    finally:
        page.close()


def _collect_matches(textpage: Any, searcher: Any) -> list[Box]:
    """Drain a text searcher into boxes in PDF points."""
    boxes: list[Box] = []
    while True:
        hit = searcher.get_next()
        if hit is None:
            return boxes
        start, count = hit
        fragments = textpage.count_rects(start, count)
        for fragment in range(fragments):
            left, bottom, right, top = textpage.get_rect(fragment)
            boxes.append((float(left), float(bottom), float(right), float(top)))


def collect_boxes(doc: Any, texts: list[str], rects: PageBoxes) -> tuple[PageBoxes, list[str]]:
    """Boxes per page from text search plus explicit rects; texts with no hit."""
    grouped: PageBoxes = {index: list(boxes) for index, boxes in rects.items()}
    unmatched: list[str] = []
    for text in texts:
        found = _search_all_pages(doc, text)
        if not found:
            unmatched.append(text)
            continue
        for index, boxes in found.items():
            grouped.setdefault(index, []).extend(boxes)
    return grouped, unmatched


def _search_all_pages(doc: Any, text: str) -> PageBoxes:
    """Every box of ``text`` across the document, grouped by page."""
    found: PageBoxes = {}
    for index in range(len(doc)):
        boxes = find_text_boxes(doc, index, text)
        if boxes:
            found[index] = boxes
    return found


def _image_draw() -> Any:
    """Lazily import PIL.ImageDraw so importers without Pillow still load."""
    return importlib.import_module("PIL.ImageDraw")


def _paint_boxes(image: Any, boxes: list[Box], scale: float, height_px: int) -> None:
    """Black out boxes on a rendered page (image origin is top-left)."""
    draw = _image_draw().Draw(image)
    for left, bottom, right, top in boxes:
        draw.rectangle(
            [left * scale, height_px - top * scale, right * scale, height_px - bottom * scale],
            fill=REDACT_FILL,
        )


def _embed_full_page(pikepdf: Any, pdf: Any, page: Any, image: Any) -> None:
    """Replace a page's content with one full-page image of its rendering."""
    rgb = image.convert("RGB")
    width_px, height_px = rgb.size
    stream = pdf.make_stream(rgb.tobytes())
    stream[pikepdf.Name.Type] = pikepdf.Name.XObject
    stream[pikepdf.Name.Subtype] = pikepdf.Name.Image
    stream[pikepdf.Name.Width] = width_px
    stream[pikepdf.Name.Height] = height_px
    stream[pikepdf.Name.ColorSpace] = pikepdf.Name.DeviceRGB
    stream[pikepdf.Name.BitsPerComponent] = 8
    name = page.add_resource(stream, pikepdf.Name.XObject)
    fresh = pikepdf.Dictionary(XObject=pikepdf.Dictionary())
    fresh.XObject[name] = stream
    page.Resources = fresh
    mediabox = page.mediabox
    page_width = float(mediabox[2]) - float(mediabox[0])
    page_height = float(mediabox[3]) - float(mediabox[1])
    content = f"q {page_width:.6f} 0 0 {page_height:.6f} 0 0 cm {name} Do Q\n"
    page.Contents = pdf.make_stream(content.encode())
    if pikepdf.Name.Annots in page:
        del page[pikepdf.Name.Annots]


def _burn_page(pikepdf: Any, pdf: Any, doc: Any, index: int, boxes: list[Box], dpi: int) -> None:
    """Render one page, black out its boxes, and rebuild it as image-only."""
    page = doc[index]
    try:
        bitmap = page.render(scale=dpi / 72)
        image = bitmap.to_pil().convert("RGB")
    finally:
        page.close()
    _paint_boxes(image, boxes, dpi / 72, image.size[1])
    _embed_full_page(pikepdf, pdf, pdf.pages[index], image)


def burn_pages(
    pikepdf: Any,
    pdfium: Any,
    source: Path,
    dest: Path,
    texts: list[str],
    rects: PageBoxes,
    dpi: int,
) -> tuple[int, list[str]]:
    """Burn texts and rects out of ``source`` into ``dest`` irreversibly.

    Only pages with boxes are rebuilt; the rest keep selectable text.
    Returns the redacted box count and the texts with no match. Texts
    with no match are reported, never raised: redaction still succeeds.
    """
    doc = pdfium.PdfDocument(str(source))
    try:
        if len(doc) == 0:
            raise ValueError("redact: the PDF has no pages")
        grouped, unmatched = collect_boxes(doc, texts, rects)
        with pikepdf.open(source) as pdf:
            for index, boxes in sorted(grouped.items()):
                _burn_page(pikepdf, pdf, doc, index, boxes, dpi)
            pdf.save(dest, linearize=True)
        return sum(len(boxes) for boxes in grouped.values()), unmatched
    finally:
        doc.close()
