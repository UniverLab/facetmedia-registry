# markitdown

User-facing notes for the `markitdown` package (`markitdown.convert`, facet
`text`), which converts `.docx`, `.xlsx` and `.pptx` documents to
Markdown on CPU using the pinned MarkItDown `0.1.10` distribution
(`markitdown[docx,pptx,xlsx]==0.1.10`, **MIT**) with zero model
dependency and no network access.

Declared licenses in `package.toml`: `MarkItDown` (**MIT**), `mammoth`
(**BSD-2-Clause**), `python-pptx` (**MIT**), `openpyxl` (**MIT**),
`pandas` (**BSD-3-Clause**), and `lxml` (**BSD-3-Clause**). The package
targets Linux on Python 3.12 (`gpu = false`, `ram_gb = 1`, `disk_gb = 1`,
`exclusive = false`).

## Inputs

### `markitdown.convert`

`markitdown.convert` writes a single `document` asset (`viewer = "document"`):

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `source` | path | yes | — | Office document (`.docx`, `.xlsx` or `.pptx`), resolved relative to the piece |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Asset base name; writes `<name>.md` |

Only `.docx`, `.xlsx` and `.pptx` extensions (case-insensitive) are
accepted; missing files or other extensions are rejected before
conversion. Each asset record sets `mime = "text/markdown"`, `seed = null`,
`inputs` (`[source]`), `params`, and `properties` (`chars`, `lines`,
`headings`, `has_table`, `has_list`).

## Verification, previews, and diagnostics

- `verify` (`verifier = "markitdown"`, `thresholds = {"structure": "heading plus table-or-list"}`)
  checks the converted Markdown directly without re-running MarkItDown:
  - Requires at least one Markdown heading (`#`–`######` followed by
    whitespace and text) AND at least one table row (`| ... |`) or list
    item (`- `, `* `, `+ `, or ordered `1. ` / `1) `).
  - Records `chars`, `lines`, `headings`, `has_table` and `has_list` in
    `metrics`, plus `metrics.reason` naming what is missing (or
    `metrics.error` if the file cannot be read). Non-empty plain text with
    no structure fails verification.
- `preview` writes `<name>.md.preview.json` (`preview = 1`,
  `kind = "document"`, `summary`, `chars`, `lines`, `headings`,
  `has_table`, `has_list`) for the `document` viewer, with `images = []`.
- `doctor` checks the six runtime imports (`markitdown`, `mammoth`,
  `pptx` / `python-pptx`, `openpyxl`, `pandas`, `lxml`) with fix
  `facet pull markitdown`:
  - `quick` depth: checks module availability via `find_spec` and skips
    conversion (`quick: imports only, no conversion run`).
  - `full` depth: imports all six modules and converts a throwaway
    Markdown-structured `.txt` input twice, requiring byte-equal output
    that passes the structure check.

## Bundled examples

One example piece sits under `packages/markitdown/examples/` and runs
completely offline:

- `examples/convert.toml` (`examples/report.docx` → `report.md`) —
  `facet example markitdown.convert --run`

## Choosing the right `text` tool

- **`markitdown`** (`markitdown.convert`): Office documents (`.docx`,
  `.xlsx`, `.pptx`) to Markdown on CPU, no models.
- **`docling`** (`docling.extract`): complex PDFs with tables and
  document hierarchy to Markdown and JSON (see [docling](docling.md)).
- **`pdf-ops`**: PDF file operations (merge, split, compress, rasterize,
  sign, redact, OCR overlay) rather than extraction.
