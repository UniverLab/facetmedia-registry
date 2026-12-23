# PDF Ops

Deterministic CPU PDF manipulation with `pikepdf` (MPL-2.0) for
structure, `pypdfium2` (Apache-2.0) for rendering, and the local
`rapidocr-onnxruntime` model (Apache-2.0) for OCR — no services, no
GPU. `pdf-ops.merge` concatenates 2+ PDFs into `<name>.pdf` in the
given order; `pdf-ops.split` extracts a 1-based inclusive page
selection (`1-3,5`) into `<name>.pdf`; `pdf-ops.compress`
recompresses streams and linearizes into `<name>.pdf` for fast web
viewing; `pdf-ops.rasterize` renders pages into `<name>-page-01.png`
files at 72–300 dpi (default 150) for visual inspection;
`pdf-ops.sign` stamps a signature image onto a page at a given
bottom-left position in PDF points; `pdf-ops.redact` burns text
strings or rectangular regions out of a PDF irreversibly;
`pdf-ops.ocr` overlays invisible OCR text on scanned pages into
`<name>.pdf` (`eng` or `spa`).

## When to use

- When a piece needs pages combined, extracted, shrunk, seen as
  images, or made searchable from scans — and nothing heavier: no
  text reflow, no generation.
- When a reviewer must look at a PDF: `rasterize` at 150 dpi gives
  readable page PNGs the image viewer shows inline.
- When a scanned PDF must read as text: `ocr` renders each page at
  300 dpi, runs the local OCR model, and writes the words back as
  invisible text aligned word by word over the scanned image.

## Pieces

```toml
capability = "pdf-ops.merge"

[[inputs.pdf]]
path = "a.pdf"

[[inputs.pdf]]
path = "b.pdf"

[inputs]
name = "combined"
```

`pdf` is an array of 2+ tables, each with a `path` resolved relative
to the piece file. `split` and `compress` take a single `pdf` path
plus `name`; `split` also takes `pages` (`1-3,5`, 1-based inclusive).
`rasterize` takes `pdf`, `name`, an optional `pages` selection
(every page when omitted), and an optional `dpi` (72–300, default
150), writing `<name>-page-01.png` per page in order. `sign` takes
`pdf`, `signature`, a 1-based `page`, `x`/`y` bottom-left coordinates
in PDF points, `scale` (> 0, applied to image pixels), and `name`,
writing `<name>.pdf`. `redact` takes `pdf`, `name`, and at least
one of `texts` (case-sensitive substrings) or `rects` (`{page, x, y,
w, h}` tables in PDF points), writing `<name>.pdf` with the same page
count and the burned content in no stream. `ocr` takes `pdf`, `lang`
(`eng` or `spa`), and `name`, writing `<name>.pdf` with the same page
count.

```toml
capability = "pdf-ops.ocr"

[inputs]
pdf = "scan.pdf"
lang = "eng"
name = "scan-searchable"
```

## Judging the result

`verify` re-opens every produced PDF with `pikepdf` and demands the
exact expected page count (the inputs' sum for `merge`, the selection
length for `split`, the input count for `compress`); for `rasterize`
it demands the expected PNG count with positive Pillow dimensions on
each. `preview` writes the document kind's fields per PDF
(`page_count` plus per-page PNGs) and the image kind's fields per
rasterized PNG. `sign` keeps the same page count and preserves
selectable text; out-of-page coordinates or an unreadable signature
fail with `invalid_input`. `redact` keeps the same page count while
the burned text extracts as nothing and survives in no stream; texts
with no match are reported in `unmatched` without failing. `ocr`
keeps the same page count and makes
the visible content extractable; an unsupported `lang` fails with
`invalid_input`. `doctor` checks the four imports, and at
`full` depth splits page 1 off a tiny 2-page PDF and rasterizes it to
PNG. See `skill/SKILL.md` for the full rules.
