---
name: typst
description: Deterministic PDFs, technical reports, Lilaq scientific plots and Touying slides compiled in milliseconds with Typst 0.15.1 — no Chromium.
---
# typst

Compile Typst sources (`.typ`) to verified PDFs, PNGs and SVGs using the
pinned single static Rust binary (`typst 0.15.1`) — no Chromium, no browser
runtime. Three capabilities: `typst.document` (`document` kind, `document`
viewer), `typst.plot` (`image` kind, `image` viewer) and `typst.slides`
(`document` kind, `slides` viewer with optional speaker notes).

## When to use

- **`typst.document`** for technical reports, specs, papers, invoices and
  multi-page documents where Typst's instant incremental layout, math,
  tables and bibliography shine.
- **`typst.plot`** for scientific figures and data plots (using Lilaq
  `@preview/lilaq` or native Typst drawing primitives) exported directly to
  verified `png` or `svg`.
- **`typst.slides`** for deterministic slide decks (using Touying
  `@preview/touying` or native page-per-slide Typst layouts) exported to
  a paginated PDF with per-slide PNG previews and optional presenter notes.
- Complements `deck` (HTML/CSS decks when browser layout is needed) and
  `letria` (long LaTeX manuscripts); choose `typst` when you want fast,
  deterministic Rust-compiled documents, plots or slides without Chromium.

## Pieces

Every capability takes `main` (path to the `.typ` file relative to the
piece; sibling assets beside it are staged automatically), `name`
(`[a-z0-9][a-z0-9-]*`, writing `<name>.pdf`, `<name>.png` or `<name>.svg`)
and `ppi` (integer `72..600`, default `144`, for PNG rasterization).

```toml
# typst.document
[inputs]
main = "report.typ"
name = "report"
ppi = 144
```

`typst.plot` adds `format` (`"png"` or `"svg"`, default `"png"`):

```toml
[inputs]
main = "plot.typ"
name = "plot"
format = "png"
ppi = 144
```

`typst.slides` adds optional `notes` (`{ page, text }`, 1-based distinct
slide numbers within the deck) carried into the `slides` viewer:

```toml
[inputs]
main = "slides.typ"
name = "slides"
ppi = 144
notes = [
  { page = 1, text = "Open with the problem statement." },
  { page = 2, text = "Walk through the benchmark table." },
]
```

Offline bundled pieces sit in `examples/report.toml`, `examples/plot.toml`
and `examples/slides.toml`. Build details and `@preview/lilaq` /
`@preview/touying` package-cache notes live in
[references/build.md](references/build.md).

## Judging the result

- `verify` checks every output deterministically without recompiling `.typ`:
  PDFs via `pypdfium2` (requiring `page_count >= 1`, plus `notes` bounds on
  `typst.slides`), PNGs via Pillow full decode (`width > 0` and
  `height > 0`), and SVGs via `ElementTree` (`<svg>` root, non-zero bytes,
  at least one drawing primitive).
- `preview` renders `preview/page-NN.png` rasters at `ppi` via `pypdfium2`
  and writes `<name>.pdf.preview.json` (carrying `notes` for
  `typst.slides`), or writes `<asset>.preview.json` matching
  `schemas/preview/image.schema.json` for `typst.plot`.
- `doctor` checks `pypdfium2` and `pillow` imports plus `typst --version`
  at `quick` depth, and compiles and verifies a 1-page PDF at `full` depth.

## Pitfalls

- `typst.plot` must produce a single page: multi-page `.typ` sources fail
  `typst compile` when targeting a single `<name>.png` or `<name>.svg`.
- `@preview/lilaq` and `@preview/touying` require those packages to be
  available in `TYPST_PACKAGE_CACHE_PATH` on offline hosts (pre-warm once or
  vendor locally beside `main`).
- Slide `notes` must use distinct 1-based `page` integers within the
  compiled PDF's page count and non-empty `text`; out-of-range or
  duplicate pages fail `run` and `verify`.
- Keep sibling assets (data CSVs, fonts, images, local `.typ` modules)
  in the same directory tree as `main` so staging copies them into the
  sandboxed `--root` build folder.

Sources: [references/sources.md](references/sources.md).
