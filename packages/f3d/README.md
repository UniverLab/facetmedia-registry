# f3d — headless 3D render previews without Blender

Render preview PNGs from 3D models and point clouds (`glTF`/`GLB`, `STEP`,
`STL`, `OBJ`, FreeCAD `.FCStd`, `IFC`, and `LAS`/`LAZ`) using the pinned
[`F3D`](https://f3d.app/) `4.0.1` binary (**BSD-3-Clause**) and `pillow`
(**MIT-CMU**), on CPU with zero Blender dependency.

## Capability

- `f3d.render` (`facet = "cad"`, `kind = "image"`, `viewer = "image"`):
  renders `source` into `<name>.png` using `--output=- --no-config --no-cache`
  at `width × height` (`1280×720` default, `64..4096`), `up` (`+Y` default),
  and `background` (`solid` or `transparent`).
- Standalone streamable formats pipe through stdin (`-`); `.las`/`.laz` (PDAL
  non-streaming) and multi-file `.gltf`/`.obj` sources stage into a temporary
  directory.

## Verification

`verify` checks PNG magic bytes, Pillow `load()`, `(width, height)`, and
`ImageStat` stddev plus non-background pixel ratio:

- `gltf`, `step`, `stl`, `obj`, `fcstd`, `ifc`: `non_bg_ratio >= 0.002`, `stddev >= 1.0`
- `pointcloud` (`las`, `laz`): `non_bg_ratio >= 0.0002`, `stddev >= 0.2`

## Binary resolution

1. `F3D_BIN` environment variable if set.
2. The pinned `f3d-4.0.1-linux-x86_64` `.tar.xz` archive fetched by
   `facet pull f3d`, unpacked once under `F3D_HOME` or beside the archive
   with a `.sha256` marker.
3. `f3d` on `PATH`.

Set `F3D_RENDERING_BACKEND` to override `--rendering-backend` (default `auto`).
Every subprocess runs with scratch `HOME` and `XDG_*` directories.

## Bundled examples

- `f3d.render` STL solid — `examples/cube.toml`: `facet example f3d.render --run`
- `f3d.render` OBJ transparent — `examples/box.toml`
