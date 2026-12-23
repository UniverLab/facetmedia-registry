# Typst build, staging, and package cache

`packages/typst/typst_bin.py` and `packages/typst/runner.py` drive the
pinned Typst `0.15.1` binary without Chromium or any host TeX installation.

## Binary resolution

`resolve_binary(req)` checks three locations in order:

1. `TYPST_BIN` environment variable (explicit path to a `typst` binary).
2. Manifest model `typst-0.15.1-linux-x86_64` via `req.model_path(...)`:
   a `.tar.xz` archive unpacked once into `_typst-0.15.1-linux-x86_64`
   beside the archive (or under `TYPST_HOME` when set), guarded by a
   `.sha256` marker so an updated archive re-extracts automatically.
3. `typst` on `PATH` as a host fallback.

## Staging and invocations

`stage_sources(main, out_dir)` copies `main` and all sibling files/folders
into a scratch temporary directory, skipping `out_dir`. Every compilation
runs inside that stage with `TYPST_PACKAGE_CACHE_PATH` set:

```bash
typst compile --root <stage> main.typ report.pdf
typst compile --root <stage> --format png --ppi 144 main.typ plot.png
typst compile --root <stage> --format svg main.typ plot.svg
typst --version
```

- `typst.document` and `typst.slides` compile `<name>.pdf` and verify
  `page_count >= 1` using `pypdfium2`.
- `typst.plot` compiles `<name>.png` (at `ppi`) or `<name>.svg` and
  verifies decoded dimensions with Pillow or `<svg>` + primitive tags via
  `xml.etree.ElementTree`.
- `preview` renders `preview/page-NN.png` with `pypdfium2` + `pillow`
  without re-running `typst`, and writes `image.schema.json` metadata for
  plots or `document`/`slides` JSON (with ordered `notes`) for PDFs.

## Lilaq and Touying packages

- Scientific plots can import Lilaq (`#import "@preview/lilaq:..."`) and
  slide decks can import Touying (`#import "@preview/touying:..."`).
- Typst stores downloaded Universe packages in `TYPST_PACKAGE_CACHE_PATH`.
  In offline environments, pre-populate that directory or place local
  modules beside `main`.
