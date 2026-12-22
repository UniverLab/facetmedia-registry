# unlimited-svg

Semantic vectorization of complex images and diagrams into clean editable
SVGs on CPU with [Unlimited-SVG](https://github.com/baidu/Unlimited-SVG)
(MIT) via `transformers` (MoE with 0.5B active parameters in BF16):
`facet run unlimited-svg.vectorize` turns one PNG, JPEG or WebP into
`<name>.svg` with structured `<g>`, `<path>`, and `<text>` elements.

`vtracer` remains the default for clean geometric input (flat logos,
icons, silhouettes). Opt in to `unlimited-svg.vectorize` explicitly per
call when semantic structure is needed for complex diagrams, charts, UI
screenshots, or photographs.

## Capabilities and pieces

`unlimited-svg.vectorize` — semantic image-to-SVG vectorization, image kind:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `image` | path | yes | — | PNG, JPEG or WebP, resolved relative to the piece |
| `name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; writes `<name>.svg` |

`run` writes one asset, `<name>.svg` (mime `image/svg+xml`). The record
carries the source raster's measured `width`/`height`, `model`
(`baidu/Unlimited-SVG`), and `license` (`MIT`) in `properties`, with
`seed` 0.

## Verification and preview

`verify` parses each SVG with ElementTree: valid XML with an `svg` root,
non-zero bytes, and at least one editable element (`path_count +
text_count >= 1`). Metrics report `root`, `bytes`, `group_count`,
`path_count`, `text_count`, `editable_elements`, and `license` (`MIT`).

`preview` writes the image kind's fields for each asset — `prompt` is
`vectorize of <image-stem>`, `seed` 0, `width`/`height` measured from
the source raster — matching `schemas/preview/image.schema.json`.

`facet doctor unlimited-svg` runs two checks: `imports` proves
`transformers`, `torch`, and Pillow import with versions, and the full
depth's `trace` runs the pipeline on a synthetic 64×64 diagram PNG and
parses the SVG for editable elements. Every failing check names
`facet pull unlimited-svg` as its fix.

## Licenses

- `Unlimited-SVG` — MIT
- `transformers` — Apache-2.0
- `pillow` — MIT-CMU
- `torch` — BSD-3-Clause

## Bundled examples

`facet example <capability> --run` copies the capability's example, with
every file it names, into a fresh folder and runs it there:

- `unlimited-svg.vectorize` — `examples/vectorize.toml`: `facet example unlimited-svg.vectorize --run`
