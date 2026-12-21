---
name: d2
description: Architecture, sequence, class and ER/SQL diagrams to verified SVG and PNG with the pinned D2 binary and its bundled open ELK engine, fully offline.
---

# d2

Compile D2 sources (`.d2`) to verified SVGs and PNGs using the pinned
single static Go binary (`d2 0.12.0`) — no browser, no downloaded models.
One capability: `d2.diagram` (`image` kind, `image` viewer). The runner
always forces the bundled open ELK layout engine (`--layout elk`), so every
render is deterministic and fully offline.

## When to use

- **`d2.diagram`** for architecture diagrams (services, containers, ports),
  sequence diagrams (`layout: sequence`, numbered messages), class diagrams
  (`shape: class`) and ER/SQL diagrams (`shape: sql-table`) exported to a
  verified `svg` or `png`.
- Complements `mermaid` (`.mmd` sources with the pinned mermaid-cli and a
  browser runtime) and `canvas` (a person marking up an image); choose `d2`
  when you want Go-compiled architecture diagrams with no browser.

## Pieces

Every piece takes `source` (path to the `.d2` file relative to the piece;
sibling assets beside it are staged automatically), `name`
(`[a-z0-9][a-z0-9-]*`, writing `<name>.svg` or `<name>.png`) and `format`
(`"svg"` or `"png"`, default `"svg"`):

```toml
# d2.diagram
[inputs]
source = "arch.d2"
name = "arch"
format = "svg"
```

## Judging the result

- `verify` parses the layout engine output, not just file existence: an SVG
  passes only with an `<svg>` root, at least one placed primitive
  (`rect`, `path`, `text`, ...) and at least one non-blank text label; a
  PNG passes only when Pillow decodes it with positive dimensions.
- `preview` writes `<asset>.preview.json` in the `image.schema.json` shape
  (`preview`, `kind`, `summary`, `name`, `prompt`, `seed`, `width`,
  `height`) for the `image` viewer.
- `doctor` reports `imports` (Pillow), `d2` (`d2 --version` from `D2_BIN`,
  the pinned model archive, or `PATH`) and, at `full` depth, compiles a
  two-node diagram and verifies its labels.

## Pitfalls

- The layout engine is not an input: the runner hardcodes `--layout elk`.
  Never declare another engine in the source; keep diagrams engine-neutral.
- `D2_BIN` overrides the binary; otherwise the runner unpacks the pinned
  `d2-0.12.0-linux-amd64` `.tar.gz` once (guarded by `.sha256`) or falls
  back to `d2` on `PATH`. Every render runs with a scratch `HOME`, and
  `D2_HOME` redirects the unpack directory — `~/.facet` is never touched.
- Diagrams stay offline: no remote icons, fonts, or imports. Bundle any
  image asset beside `source` so staging picks it up.
- Example pieces: `examples/arch.toml`, `examples/sequence.toml`,
  `examples/class.toml`, `examples/er.toml` (each naming its
  `examples/<stem>.d2` source: `examples/arch.d2`,
  `examples/sequence.d2`, `examples/class.d2`, `examples/er.d2`).
