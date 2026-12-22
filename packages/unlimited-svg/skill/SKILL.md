---
name: unlimited-svg
description: Semantically vectorize complex images and diagrams into editable SVGs with Unlimited-SVG via transformers on CPU.
---
# unlimited-svg

`unlimited-svg.vectorize` converts complex raster images and diagrams into
clean, editable SVGs with Unlimited-SVG (MIT) through `transformers` using
a Mixture-of-Experts decoder (0.5B active parameters in BF16 on CPU). It
preserves semantic structure — `<g>` groups, `<path>` geometry and
`<text>` labels — so the result can be edited directly in a vector tool.

## When to use

Choose semantic vectorization (`unlimited-svg.vectorize`) explicitly per
call when geometric pixel tracing would shatter the image into noise. Keep
`vtracer` (`vtracer.trace`) as the default for crisp flat art.

| Method | Capability | Best for | Default? |
|---|---|---|---|
| Semantic vectorization | `unlimited-svg.vectorize` | Complex diagrams, UI screenshots, charts with labels, and photographs that need structured `<g>`, `<path>`, and `<text>` elements | No — opt in explicitly per call |
| Geometric tracing | `vtracer.trace` | Clean geometric art: flat logos, icons, silhouettes, and crisp line work with deterministic splines | Yes — default for clean geometric input |

Use `unlimited-svg.vectorize` when you need:

- Diagrams and flowcharts with boxes, arrows, grids, and readable labels
  kept as editable SVG `<text>` and grouped `<g>` shapes.
- Complex illustrations or photographic sources where pixel-by-pixel
  tracing produces thousands of unusable fragments.
- Explicit semantic output when the piece asks for editable vector layers.

## Pieces

```toml
capability = "unlimited-svg.vectorize"

[inputs]
image = "diagram.png"
name = "diagram"
```

`image` is the raster to vectorize (PNG, JPEG or WebP), resolved relative
to the piece file. `name` is the asset base name (`[a-z0-9][a-z0-9-]*`);
the runner writes `<name>.svg` into the output directory.

The output record carries the measured source raster `width`/`height`,
`model` (`baidu/Unlimited-SVG`), `license` (`MIT`), and `seed` (`0`).

## Judging the result

`verify` parses each SVG with ElementTree: valid XML, an `svg` root,
non-zero bytes, and at least one editable element (`path_count +
text_count >= 1`). Metrics report `root`, `bytes`, `group_count`,
`path_count`, `text_count`, `editable_elements`, and `license` (`MIT`).

`preview` writes the image kind's fields for each asset — `prompt` is
`vectorize of <image-stem>`, `seed` 0, `width`/`height` measured from
the source raster — matching `schemas/preview/image.schema.json`.

A person judges the SVG by opening it in a vector editor: labels should
remain selectable `<text>` elements rather than jagged blobs, logical
blocks should sit inside `<g>` groups, and connectors should be clean
`<path>` curves.

`facet doctor unlimited-svg` runs two checks: `imports` proves
`transformers`, `torch` and Pillow import with versions, and the full
depth's `trace` runs the pipeline on a synthetic 64×64 diagram PNG and
parses the SVG for editable elements. Every failing check names
`facet pull unlimited-svg` as its fix.

## Pitfalls

- **Do not use it as the default for logos or icons.** For clean geometric
  input with crisp edges and flat fills, `vtracer.trace` is faster,
  lighter, and strictly deterministic. Call `unlimited-svg.vectorize`
  explicitly per call only when semantic structure is needed.
- **CPU BF16 inference takes more memory and time.** The package declares
  `ram_gb = 8` and `disk_gb = 8` because the MoE weights sit in BF16 with
  0.5B active parameters per token. Long SVGs take far longer than a
  `vtracer` pass.
- **Inspect generated `<text>` and `<path>` elements.** Semantic decoding
  can paraphrase dense labels or drop fine grid lines; run `verify` and
  review the SVG visually before publishing.
- **A lone `<g>` group is not editable content.** Empty groups fail
  verification; the SVG must contain at least one `<path>` or `<text>`.
- **Keep the license record.** Unlimited-SVG is MIT-licensed; verify and
  asset records carry `license: "MIT"` alongside the `package.toml`
  `[[licenses]]` entries.

Sources for these rules, with their licences, are in
`skill/references/sources.md`.
