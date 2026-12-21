# docling — structured PDF extraction on CPU (GPU optional)

Complex PDFs (headings, reading-order hierarchy, and tables) extracted
to Markdown and Docling JSON with
[Docling](https://github.com/docling-project/docling) (`2.159.1`, **MIT**).
One capability, `docling.extract`, writing `<name>.md`, `<name>.json`, or
both (`kind = "text"`). CPU is the default path (`device = "cpu"`) and
works without CUDA; `device = "cuda"` or `"auto"` enables optional GPU
acceleration when PyTorch CUDA is available.

## Capability and pieces

`docling.extract` — text kind:

| Field | Type | Required | Default | Notes |
| --- | --- | --- | --- | --- |
| `source` | path | yes | — | PDF document (`.pdf`), resolved relative to the piece |
| `name` | string | yes | — | Asset base name matching `^[a-z0-9][a-z0-9-]*$` |
| `format` | enum | no | `both` | `markdown`, `json`, or `both` |
| `device` | enum | no | `cpu` | `cpu`, `cuda` (requires CUDA), or `auto` |
| `ocr` | boolean | no | `false` | Enable OCR for scanned PDFs |

Each asset record sets `kind = "text"`, `seed = null`, `inputs`
(`[source]`), `params`, and `properties` (`license = "MIT"`, `device`,
`ocr`, `headings`, `tables`, plus `chars` or `table_cells`).

## Verification

`verify` checks structure and table fidelity directly through
`structure.py` (`verifier = "docling"`):

- `<name>.md`: at least one `#` heading, at least one valid GFM table
  (header, `|---|` separator, >=1 data row, >=2 uniform columns), and
  `bad_tables == 0`.
- `<name>.json`: `texts` contains a `title` or `section_header`,
  `body.children` is non-empty, and at least one table has
  `num_cols >= 2`, `num_rows >= 2`, and `>= 2` non-empty `table_cells`
  inside grid bounds.

`preview` writes `<asset>.preview.json` conforming to
`generic.schema.json` (`preview = 1`, `kind = "text"`). `doctor` checks
core imports (`docling`, `docling_core`, `docling_parse`, `pypdfium2`,
`torch`, `pydantic`) and CPU/CUDA resolution at `quick` depth, and
exercises offline `PdfPipelineOptions`/`PdfFormatOption` construction
plus structural verification at `full` depth.
