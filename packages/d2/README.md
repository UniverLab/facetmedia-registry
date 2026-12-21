# d2 — architecture diagrams to SVG and PNG without a browser

Compile `.d2` sources to verified SVGs and PNGs in milliseconds using the
pinned [`D2`](https://github.com/d2lang/d2) `0.12.0` single static Go binary
(**MPL-2.0**) with its bundled open **ELK** layout engine, plus `pillow`
(**MIT-CMU**) for PNG verification. No browser or headless runtime is used,
and the render is fully offline.

## Capability

- `d2.diagram` (`kind = "image"`, `viewer = "image"`): compiles `source`
  into `<name>.svg` or `<name>.png`. SVG output is verified by parsing the
  layout result (an `<svg>` root with placed primitives and at least one
  text label); PNG output is decoded with Pillow. An `image.schema.json`
  preview is written per asset.

## Binary resolution

1. `D2_BIN` environment variable if set.
2. The pinned `d2-0.12.0-linux-amd64` `.tar.gz` model archive fetched by
   `facet pull d2`, extracted once with a `.sha256` marker.
3. `d2` on `PATH`.

Every render forces `--layout elk` and runs with `HOME` pointed at an
isolated scratch directory, so nothing is read from or written to `~/.facet`.

## Bundled examples

- `d2.diagram` architecture — `examples/arch.toml`: `facet example d2.diagram --run`
- `d2.diagram` sequence — `examples/sequence.toml`
- `d2.diagram` class — `examples/class.toml`
- `d2.diagram` ER/SQL — `examples/er.toml`

Each piece names its `.d2` source (`examples/arch.d2`,
`examples/sequence.d2`, `examples/class.d2`, `examples/er.d2`), which the
runner stages and compiles offline.
