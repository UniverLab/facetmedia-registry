---
name: docling
description: Structured PDF extraction of tables and document hierarchy to Markdown and JSON with Docling, CPU-first with optional CUDA GPU.
---
# docling

Extract complex PDFs — multi-column layouts, section hierarchy, and
structured tables — into Markdown and Docling JSON with
[Docling](https://github.com/docling-project/docling) (**MIT**,
commercial use allowed). One capability, `docling.extract`, writing the
`text` kind as `<name>.md`, `<name>.json`, or both (`format = "both"`).
Runs on CPU by default (`device = "cpu"`) with no CUDA requirement, and
optionally accelerates on CUDA (`device = "cuda"` or `"auto"`).

## When to use

- **`docling`** (`docling.extract`): when the source is a PDF with
  tables, headings, and reading-order hierarchy that must become
  structured Markdown and/or Docling JSON.
- **`markitdown`** (`markitdown.convert`): when the source is an Office
  document (`.docx`, `.xlsx`, `.pptx`) rather than a PDF; instant on
  CPU with no deep-learning models.
- **`pdf-ops`**: when the job is PDF manipulation — merging, splitting,
  compressing, rasterizing pages to PNG, stamping signatures, redacting,
  or adding an invisible OCR text layer to a scanned PDF — rather than
  extracting tables and hierarchy into Markdown/JSON.
- Set `ocr = true` only for scanned or image-only PDFs; leave `ocr = false`
  (default) for digital PDFs with an embedded text stream.

## Pieces

```toml
capability = "docling.extract"

[inputs]
source = "report.pdf"
name = "report"
format = "both"
device = "cpu"
ocr = false
```

`source` is resolved relative to the piece file and must point to a
`.pdf`. `name` matches `^[a-z0-9][a-z0-9-]*$` and writes `<name>.md`
and/or `<name>.json` beside the piece depending on `format` (`"markdown"`,
`"json"`, or `"both"`). `device` defaults to `"cpu"`; `"cuda"` fails
if CUDA is unavailable, while `"auto"` picks CUDA when `torch.cuda.is_available()`
and falls back to CPU otherwise.

## Judging the result

`verify` checks structure and table fidelity without re-running Docling:

- **Markdown** (`<name>.md`): requires at least one `#` heading, at
  least one valid GFM table (header row, `|---|` separator, at least one
  data row, at least two uniform columns), and zero malformed tables.
- **JSON** (`<name>.json`, Docling `export_to_dict()`): requires at least
  one `title` or `section_header` item in `texts`, a non-empty
  `body.children` list, and at least one table with `num_cols >= 2`,
  `num_rows >= 2`, and at least two non-empty `table_cells` within grid
  bounds.

`facet preview <asset> --json` writes `<asset>.preview.json` conforming
to `generic.schema.json` (`kind = "text"`).

## Pitfalls

- Requesting `device = "cuda"` on a CPU-only machine fails immediately
  with an error instead of falling back; use `device = "cpu"` (default)
  or `device = "auto"`.
- Passing a `.docx`, `.xlsx`, `.pptx`, or plain text file to
  `docling.extract` is refused; route Office documents to `markitdown`.
- Scanned PDFs extracted with `ocr = false` can yield empty text or
  missing tables; enable `ocr = true` (or add a searchable text layer
  with `pdf-ops.ocr`) when the PDF has no text layer.
- First-time extraction downloads Docling's layout and table-structure
  weights into its cache unless pre-populated; check `facet doctor docling`
  before batch runs.
