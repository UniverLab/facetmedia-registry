---
name: f3d
description: Headless 3D render previews (glTF/GLB, STEP, STL, OBJ, FreeCAD, IFC, LAS/LAZ point clouds) to verified PNGs with the pinned F3D binary, without Blender.
---

# f3d

Render headless 3D previews from CAD, mesh, BIM, and LiDAR point-cloud files to
verified PNG images using the pinned F3D 4.0.1 binary (**BSD-3-Clause**) and
Pillow (**MIT-CMU**), completely on CPU without Blender or any external 3D
application. One capability: `f3d.render` (`image` kind, `image` viewer).

## When to use

- **`f3d.render`** for fast headless preview stills of `.glb`, `.gltf`,
  `.step`, `.stp`, `.stl`, `.obj`, `.fcstd`, `.ifc`, `.las`, and `.laz` files.
- Choose `f3d` when you want deterministic offscreen previews (`--no-config`,
  `--no-cache`) with zero Blender installation; choose `cad` or `sculta` to
  author parametric 3D solids, or `blender` for ray-traced studio scenes.

## Pieces

Every piece specifies `source` (path to the 3D or point-cloud file relative to
the piece), `name` (`^[a-z0-9][a-z0-9-]*$`, writing `<name>.png`), and
optional `width` (`1280`, `64..4096`), `height` (`720`, `64..4096`), `up`
(`+Y`, `+Z`, `-Y`, `-Z`, `+X`, `-X`; default `+Y`), and `background`
(`solid` or `transparent`; default `solid`):

```toml
# f3d.render
[inputs]
source = "cube.stl"
name = "cube"
width = 1280
height = 720
up = "+Y"
background = "solid"
```

## Judging the result

- `verify` validates the rendered PNG directly without re-running F3D: checks
  the PNG magic bytes, Pillow `load()`, exact `(width, height)`, and `ImageStat`
  stddev plus non-background pixel coverage against format thresholds:
  - Mesh/CAD/BIM (`gltf`, `step`, `stl`, `obj`, `fcstd`, `ifc`):
    `non_bg >= 0.002`, `stddev >= 1.0`.
  - Point clouds (`las`, `laz`): `non_bg >= 0.0002`, `stddev >= 0.2`.
- `preview` writes `<asset>.preview.json` conforming to `image.schema.json`
  for the `image` viewer.
- `doctor` checks Pillow and `f3d --version` at `quick` depth; at `full`
  depth it also probes `f3d --list-readers` and renders an STL cube via
  stdin/stdout (`--output=-`).

## Pitfalls

- `F3D_BIN` overrides the binary; otherwise the runner unpacks the pinned
  `f3d-4.0.1-linux-x86_64` `.tar.xz` once under `F3D_HOME` or beside the
  archive (guarded by `.sha256`), or falls back to `f3d` on `PATH`.
- `F3D_RENDERING_BACKEND` overrides `--rendering-backend` (default `auto`).
  Every invocation runs with isolated scratch `HOME` and `XDG_*` directories
  so `~/.facet` is never touched.
- Streamable standalone files (`.glb`, `.step`, `.stp`, `.stl`, `.fcstd`,
  `.ifc`, standalone `.gltf`/`.obj`) stream via stdin (`-`); `.las`/`.laz`
  (PDAL non-streaming) and multi-file `.gltf`/`.obj` sources with external
  `.bin`/`.mtl`/texture siblings are staged into a temporary directory.
- Bundled examples: `examples/cube.toml` (`examples/cube.stl`) and
  `examples/box.toml` (`examples/box.obj`).
