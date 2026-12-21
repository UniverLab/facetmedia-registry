---
name: pdf-ops
description: Deterministic CPU PDF merge, split, compress, rasterize, sign, redact and OCR — combine, extract, linearize, render PNGs, stamp signatures, burn text, transcribe scans.
---
# pdf-ops

`pdf-ops` manipulates PDFs deterministically on CPU with `pikepdf`
(QPDF) for structure, `pypdfium2` (PDFium) for rendering, and the
local `rapidocr-onnxruntime` model for OCR:

- `pdf-ops.merge` concatenates 2+ PDFs into `<name>.pdf`, in order.
- `pdf-ops.split` extracts a page selection into `<name>.pdf`.
- `pdf-ops.compress` recompresses streams and linearizes into `<name>.pdf`.
- `pdf-ops.rasterize` renders pages into `<name>-page-01.png`, etc.
- `pdf-ops.sign` stamps a signature image onto one page of a PDF.
- `pdf-ops.ocr` overlays invisible OCR text on scanned pages into
  `<name>.pdf` so they read as searchable documents.
- `pdf-ops.redact` burns text strings or rectangular regions out of a
  PDF into `<name>.pdf` so the content is no longer recoverable.

## When to use

- When a piece needs pages combined, extracted, shrunk, seen as
  images, or made searchable from scans — and nothing heavier: no
  text reflow, no generation.
- When a reviewer must look at a PDF: `rasterize` at 150 dpi gives
  readable page PNGs the image viewer shows inline.
- When a PDF needs a visible signature stamp at a known position.
- When a scanned PDF must read as text: `ocr` renders each page at
  300 dpi, runs the local OCR model (`eng` or `spa`), and writes the
  words back as invisible text aligned word by word over the image.
- When text must leave a PDF for good: `redact` burns the strings or
  regions so they extract as nothing and survive in no stream — a
  black box drawn on top without rebuilding the page is not
  redaction.
- When the work is heavier — layout analysis, form filling — leave
  it to a dedicated document package; `pdf-ops` only moves,
  squeezes, pictures, stamps, and transcribes pages.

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

`pdf` is an array of 2+ tables, each with a `path` resolved relative to
the piece file. Every capability takes a `name` matching
`^[a-z0-9][a-z0-9-]*$`; document capabilities write `<name>.pdf`.

```toml
capability = "pdf-ops.split"

[inputs]
pdf = "doc.pdf"
pages = "1-3,5"
name = "excerpt"
```

`pages` is a 1-based inclusive selection: single pages (`5`), ranges
(`1-3`), or comma-separated mixes (`1-3,5`). Out-of-range pages fail
the piece. `compress` takes only `pdf` and `name`.

```toml
capability = "pdf-ops.rasterize"

[inputs]
pdf = "doc.pdf"
name = "doc-shots"
pages = "1-2"
dpi = 150
```

`rasterize` writes one PNG per page as `<name>-page-01.png`, in page
order. `pages` is optional (renders every page when omitted); `dpi`
is an integer from 72 to 300, defaulting to 150.

```toml
capability = "pdf-ops.sign"

[inputs]
pdf = "doc.pdf"
signature = "signature.png"
page = 1
x = 72
y = 72
scale = 0.25
name = "signed-doc"
```

`sign` writes `<name>.pdf` with the signature image drawn on the given
1-based `page`. `x` and `y` are the signature bottom-left corner in PDF
points (origin at the page bottom-left). `scale` multiplies the image
pixel size (`width_px * scale`, `height_px * scale` in points) and must
be greater than 0.

```toml
capability = "pdf-ops.redact"

[inputs]
pdf = "doc.pdf"
texts = ["ALPHA", "BRAVO"]
name = "redacted-doc"
```

`redact` writes `<name>.pdf` with the same page count as the source:
every page holding a `texts` match or a `rects` region is rasterized
at 150 dpi, painted black over each box, and rebuilt as an image-only
page, so the burned content extracts as nothing and survives in no
stream of the file. `texts` matches case-sensitive substrings wherever
they occur; `rects` is an array of `{page, x, y, w, h}` tables in PDF
points from the page bottom-left, with 1-based `page` and `w`/`h`
greater than 0. At least one of `texts` or `rects` is required. Texts
with no match are reported in `unmatched` and never fail the piece;
only affected pages lose selectability, the rest keep their text.

```toml
capability = "pdf-ops.ocr"

[inputs]
pdf = "scan.pdf"
lang = "eng"
name = "scan-searchable"
```

`ocr` writes `<name>.pdf` with the same page count as the source:
each page is rendered at 300 dpi, read by the local OCR model, and
the recognized words are written back as invisible text (`3 Tr`)
positioned word by word over the scanned image, so the visible
content extracts as text. `lang` is `eng` for English or `spa` for
Spanish; anything else fails the piece.

## Judging the result

`verify` re-opens every produced PDF with `pikepdf` and demands the
exact expected page count: the sum of the inputs for `merge`, the
selection length for `split`, the input count for `compress`,
`sign` and `redact`, and the source count for `ocr`. A
wrong count fails. For `rasterize` it demands the expected PNG count
with positive Pillow dimensions on each. `preview` writes the
document kind's fields for each PDF — `page_count` plus per-page PNGs
rendered at 150 dpi — and the image kind's fields for each rasterized
PNG: `prompt` is `pdf-ops rasterize of <stem>`, `seed` 0 because the
render is deterministic and the seed only labels the record, and
`width`/`height` measured from the file. For `sign` it re-opens the
produced PDF and demands the same page count as the source; the signed
PDF keeps selectable text and leaves other pages intact. For `ocr`
it re-opens the produced PDF and demands the source page count; the
visible content must extract as text. For `redact` it re-opens the
produced PDF and demands the source page count; the burned text must
extract as nothing and appear in no stream of the file.

## Pitfalls

- **`pdf` is tables, not strings.** `merge` takes `[[inputs.pdf]]`
  tables each with a `path`; an array of bare strings fails validation.
- **Pages are 1-based and inclusive.** `1-3` keeps pages 1, 2, and 3;
  there is no page 0, and `3-1` is rejected — write `1-3`.
- **Duplicates collapse.** `1,1-2` renders pages 1 and 2 once each, in
  first-seen order; repeat a page by running the piece twice instead.
- **Compress may not shrink.** Already-compressed PDFs can grow
  slightly after linearization; the guarantee is structural validity
  and the same page count, not fewer bytes.
- **Rasterize names carry the page.** The asset is
  `<name>-page-01.png` with 2 digits; a PDF with 100+ pages still
  numbers `100` plainly — sort by the numeric suffix, not the string.
- **Sign coordinates are bottom-left PDF points.** `x` and `y` are
  measured from the page bottom-left in points; `scale` is applied to
  the signature image pixel size. A position outside the page, an
  unreadable signature image, or a 1-based `page` outside the document
  fails with `invalid_input`.
- **Redaction burns; it never fails on a miss.** A pattern with no
  match lands in `unmatched` and the piece still passes — check that
  list instead of retrying. Only pages holding a box are rebuilt as
  images; the rest keep selectable text.
- **OCR speaks `eng` or `spa`.** `lang` takes only those two codes;
  any other value fails with `invalid_input`. The model runs locally
  on CPU — no service, no download at piece time — and the output
  keeps the scanned image with invisible text laid over it.

Sources for these rules, with their licences, are in
`skill/references/sources.md`.
