# markitdown

User-facing notes for the `markitdown` package (`markitdown.convert`),
which converts `.docx`, `.xlsx` and `.pptx` documents to Markdown
instantly on CPU with the pinned MarkItDown `0.1.10` distribution — with
zero model dependency.

## Inputs

### `markitdown.convert`

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `source` | path | yes | — | Office document (docx, xlsx or pptx), resolved relative to the piece |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Asset base name; writes `<name>.md` |

## Verification and previews

- `verify` checks the converted Markdown's structure directly without
  re-running the conversion: it passes only with at least one `#`
  heading AND at least one `| ... |` table row or `- ` list item, and
  records `metrics.reason` naming what is missing. A non-empty file with
  no structure still fails.
- `preview` writes `<name>.md.preview.json` (document viewer) with the
  structure counts (`headings`, `has_table`, `has_list`, `chars`, `lines`).
- `doctor` checks the converter imports at `quick` depth, and runs a
  throwaway conversion twice demanding byte-equal output at `full` depth.
