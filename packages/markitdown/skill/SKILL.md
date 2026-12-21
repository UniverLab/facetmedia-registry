---
name: markitdown
description: Instant Office-to-Markdown conversion on CPU with MarkItDown, no models and no GPU.
---
# markitdown

Convert Office documents (`.docx`, `.xlsx`, `.pptx`) to Markdown in seconds
with [MarkItDown](https://github.com/microsoft/markitdown) (**MIT**,
commercial use allowed). One capability, `markitdown.convert`, writing the
`document` kind as `<name>.md`. No model, no GPU, no network: the pinned
distribution plus its `docx`/`pptx`/`xlsx` extras converts fully offline in
about 1 GB of RAM.

## When to use

- `markitdown.convert` for an Office document that must become Markdown
  fast — a report, a spreadsheet, a slide deck — with headings, tables and
  lists preserved.
- The machine needs nothing special: CPU only, no model download, no API
  key. One conversion takes seconds, not minutes.
- Use `deck`, `typst` or `letria` when the job is producing a document;
  use `markitdown` when the job is reading an Office document into Markdown.
- Only `docx`, `xlsx` and `pptx` convert; anything else is refused with an
  `invalid_input` naming the extension.

## Pieces

One document per piece: a `source` path and a `name` matching
`[a-z0-9][a-z0-9-]*`.

```toml
[inputs]
source = "report.docx"
name = "report"
```

`source` is resolved relative to the piece file. `name` writes `<name>.md`
beside the piece. The asset records the structure counts in `properties`
(`headings`, `has_table`, `has_list`) and the source in `inputs`.

## Judging the result

`verify` reads the converted Markdown and fails shut on structure, not on
size: it passes only with at least one `#` heading AND at least one table
row (`| a | b |`) or list item (`- item`). A conversion that drops the
document's structure — or an empty file — fails with `metrics.reason`
naming what is missing. `facet preview <name>.md --json` writes the
document preview with the same counts for the gallery.

## Pitfalls

- Scanned PDFs and image-only documents have no text layer: MarkItDown
  converts what the file declares, it does not OCR the page.
- Password-protected or corrupt Office files fail the conversion with the
  SDK's error; re-save the document unprotected and convert again.
- Spreadsheets convert sheet by sheet as Markdown tables; charts and
  embedded drawings become their alt text, not data.
- Slide notes convert inline after their slide; very large decks still
  convert in seconds but verify on the same structure rule.
