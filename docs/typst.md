# typst

User-facing notes for the `typst` package (`typst.document`, `typst.plot`,
`typst.slides`), which compiles `.typ` sources to deterministic PDFs,
scientific plots (Lilaq), and slide decks (Touying) in milliseconds using
the pinned Typst `0.15.1` binary — with zero Chromium dependency.

## Inputs

### `typst.document`

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `main` | path | yes | — | Main `.typ` file, resolved relative to the piece; sibling assets are staged with it |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Asset base name; writes `<name>.pdf` |
| `ppi` | integer | no | `144` (`72..600`) | Resolution in PPI for per-page `preview/page-NN.png` rasters |

### `typst.plot`

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `main` | path | yes | — | Single-page `.typ` plot source (Lilaq or native Typst) |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Asset base name; writes `<name>.png` or `<name>.svg` |
| `format` | enum | no | `"png"` (`png`, `svg`) | Output image format |
| `ppi` | integer | no | `144` (`72..600`) | Rasterization resolution when `format = "png"` |

### `typst.slides`

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `main` | path | yes | — | Slide `.typ` source (Touying or native Typst) |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Asset base name; writes `<name>.pdf` |
| `ppi` | integer | no | `144` (`72..600`) | Resolution in PPI for per-page slide rasters |
| `notes` | array | no | `[]` | Optional `{ page, text }` tables (`page >= 1`, distinct, within deck) |

## Verification and previews

- `verify` checks produced artifacts directly without re-running Typst:
  - PDFs (`typst.document`, `typst.slides`): opened with `pypdfium2`,
    requiring `page_count >= 1` (and validating `notes` bounds on slides).
  - PNGs (`typst.plot`): decoded with Pillow, requiring `width > 0` and
    `height > 0`.
  - SVGs (`typst.plot`): parsed with `xml.etree.ElementTree`, requiring an
    `<svg>` root, non-zero byte size, and at least one drawing primitive.
- `preview` renders `preview/page-NN.png` at `ppi` via `pypdfium2` and
  writes `document`/`slides` preview JSON (carrying ordered `notes` for
  `typst.slides`), or writes `image.schema.json` metadata for `typst.plot`.
- `doctor` checks `pypdfium2`/`pillow` imports and `typst --version` at
  `quick` depth, and compiles a 1-page PDF at `full` depth.

## Offline package cache and examples

Typst invocations pass `TYPST_PACKAGE_CACHE_PATH` (preserving an operator's
value when already set). Offline hosts can pre-warm `@preview/lilaq` and
`@preview/touying` into that cache directory or vendor modules beside `main`.

The bundled examples (`examples/report.toml`, `examples/plot.toml`,
`examples/slides.toml`) use pure standard-library Typst so `facet example`
runs completely offline:

- `facet example typst.document --run`
- `facet example typst.plot --run`
- `facet example typst.slides --run`
