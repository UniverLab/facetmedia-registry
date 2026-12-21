# typst — deterministic documents, plots and slides without Chromium

Compile `.typ` sources to verified PDFs, PNGs and SVGs in milliseconds
using the pinned [`Typst`](https://github.com/typst/typst) `0.15.1` single
static Rust binary (**Apache-2.0**), complemented by the **Lilaq** (**MIT**)
and **Touying** (**MIT**) ecosystem, `pypdfium2` (**Apache-2.0**) and
`pillow` (**MIT-CMU**). No Chromium or headless browser is used.

## Capabilities

- `typst.document` (`kind = "document"`, `viewer = "document"`): compiles
  `main` into `<name>.pdf` and rasterizes per-page `preview/page-NN.png`
  images at `ppi` (default `144`).
- `typst.plot` (`kind = "image"`, `viewer = "image"`): compiles a
  single-page plot (`Lilaq` or native Typst) to `<name>.png` or
  `<name>.svg`, verified with Pillow or XML `ElementTree`, with an
  `image.schema.json` preview.
- `typst.slides` (`kind = "document"`, `viewer = "slides"`): compiles a
  slide deck (`Touying` or native Typst) to `<name>.pdf`, verifies page
  count and optional `notes` (`{ page, text }`), and writes the slides
  preview for the presenter viewer.

## Binary resolution and package cache

1. `TYPST_BIN` environment variable if set.
2. The pinned `typst-0.15.1-linux-x86_64` `.tar.xz` model archive fetched by
   `facet pull typst`, extracted once with a `.sha256` marker.
3. `typst` on `PATH`.

Subprocess calls pass `TYPST_PACKAGE_CACHE_PATH` (respecting an existing
value) so Typst package caching stays isolated and never touches `~/.facet`.

## Bundled examples

- `typst.document` — `examples/report.toml`: `facet example typst.document --run`
- `typst.plot` — `examples/plot.toml`: `facet example typst.plot --run`
- `typst.slides` — `examples/slides.toml`: `facet example typst.slides --run`
