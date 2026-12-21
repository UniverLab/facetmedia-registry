# docling

User-facing notes for the `docling` package (`docling.extract`, facet
`text`), which extracts structured PDFs — section hierarchy and tables —
to Markdown (`<name>.md`) and/or Docling JSON (`<name>.json`) using the
pinned Docling `2.159.1` distribution (`docling==2.159.1`, **MIT**). CPU
execution is the default (`device = "cpu"`) and requires no CUDA; GPU is
optional (`device = "cuda"` or `"auto"`).

Declared licenses in `package.toml`: `docling` (**MIT**), `docling-core`
(**MIT**), `docling-parse` (**MIT**), `docling-ibm-models` (**MIT**),
`pydantic` (**MIT**), `pypdfium2` (**Apache-2.0**), `rapidocr`
(**Apache-2.0**), and `torch` (**BSD-3-Clause**). Targets Linux on
Python 3.12 (`gpu = false`, `ram_gb = 4`, `disk_gb = 4`,
`exclusive = true`).

## Choosing the right `text` tool

- **`docling`** (`docling.extract`): structured extraction of complex PDFs
  with tables and document hierarchy to Markdown and JSON.
- **`markitdown`** (`markitdown.convert`): instant CPU conversion of
  Office documents (`.docx`, `.xlsx`, `.pptx`) to Markdown with no models.
- **`pdf-ops`**: deterministic PDF file operations (merge, split,
  compress, rasterize to PNG, sign, redact, and invisible OCR overlay).

## Inputs

### `docling.extract`

`docling.extract` writes one or two `text` assets (`viewer = "generic"`):

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `source` | path | yes | — | `.pdf` file resolved relative to the piece |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Writes `<name>.md`, `<name>.json`, or both |
| `format` | enum | no | `both` | `markdown`, `json`, or `both` |
| `device` | enum | no | `cpu` | `cpu`, `cuda` (fails if CUDA absent), or `auto` |
| `ocr` | boolean | no | `false` | Enable OCR for scanned PDFs |

Each asset record includes `license = "MIT"`, `device`, `headings`, and
`tables` in `properties`.

## Verification, previews, and diagnostics

- `verify` (`verifier = "docling"`) delegates to `structure.py` without
  loading Docling or PyTorch:
  - Markdown (`<name>.md`): requires at least one `#` heading, at least
    one valid GFM table (header row, `|---|` separator, at least one
    row, at least two uniform columns), and `bad_tables == 0`.
  - JSON (`<name>.json`, `export_to_dict()`): requires at least one
    `title` or `section_header` in `texts`, non-empty `body.children`,
    and at least one table with `num_cols >= 2`, `num_rows >= 2`, and
    at least two non-empty `table_cells` within bounds.
- `preview` writes `<asset>.preview.json` conforming to
  `schemas/preview/generic.schema.json` (`preview = 1`, `kind = "text"`,
  `summary <= 160` chars, scalar `fields`, `images = []`).
- `doctor` checks `docling`, `docling_core`, `docling_parse`,
  `pypdfium2`, `torch`, and `pydantic` plus CPU/CUDA resolution; at
  `full` depth it also instantiates offline `PdfPipelineOptions` and
  `PdfFormatOption` and exercises `structure.py` without downloading
  models.

## Bundled example

One example piece sits under `packages/docling/examples/`:

- `examples/extract.toml` (`examples/report.pdf` → `report.md` and
  `report.json`) — `facet example docling.extract --run`
