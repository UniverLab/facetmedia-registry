# markitdown — instant Office-to-Markdown on CPU

Office documents (`.docx`, `.xlsx`, `.pptx`) converted to Markdown in
seconds with [MarkItDown](https://github.com/microsoft/markitdown.git)
(`0.1.10`, **MIT**). One capability, `markitdown.convert`, writing
`<name>.md`. No model, no GPU, no network: the pinned distribution plus
its `docx`/`pptx`/`xlsx` extras converts fully offline in about 1 GB of
RAM, so this is the lightest text-extraction package in the registry.
Heavier extraction (OCR, vision models) belongs to the specialized
packages; this one is the instant Office path.

## Capability and pieces

`markitdown.convert` — document kind:

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `source` | path | yes | Office document (docx, xlsx or pptx), resolved relative to the piece |
| `name` | string | yes | Asset base name matching `^[a-z0-9][a-z0-9-]*$`; writes `<name>.md` |

The asset records structure counts in `properties` (`chars`, `lines`,
`headings`, `has_table`, `has_list`), the inputs in `params`, and the
source path in `inputs`.

## Verification

`verify` fails shut on structure: the Markdown passes only with at least
one `#` heading AND at least one `| ... |` table row or `- ` list item.
`metrics.reason` names what is missing. `preview` writes
`<name>.md.preview.json` with the same counts for the document viewer.
`doctor` proves the converter imports at `quick` depth, and runs a
throwaway conversion twice demanding byte-equal output at `full` depth.
