# f3d

User-facing notes for the `f3d` package (`f3d.render`, facet `cad`), which
renders headless 3D previews of CAD, mesh, BIM, and point-cloud files to
verified PNG images using the pinned F3D `4.0.1` binary (**BSD-3-Clause**)
and `pillow` (**MIT-CMU**), on CPU with zero Blender dependency.

## Inputs

### `f3d.render`

`f3d.render` writes a single `image` asset (`viewer = "image"`):

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `source` | path | yes | — | 3D model or point-cloud file resolved relative to the piece |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Asset base name; writes `<name>.png` |
| `width` | integer | no | `1280` (`64..4096`) | Output width in pixels |
| `height` | integer | no | `720` (`64..4096`) | Output height in pixels |
| `up` | enum | no | `"+Y"` (`+Y`, `+Z`, `-Y`, `-Z`, `+X`, `-X`) | Up axis vector |
| `background` | enum | no | `"solid"` (`solid`, `transparent`) | Solid background or transparent alpha (`--no-background`) |

## Supported formats

| Extension | Family | F3D reader | Plugin | Transport | Verify thresholds |
| --- | --- | --- | --- | --- | --- |
| `.glb` | `gltf` | `GLB` | `native` | stdin (`-`) | `non_bg >= 0.002`, `stddev >= 1.0` |
| `.gltf` | `gltf` | `GLTF` | `native` | stdin (`-`) or staged dir (external URIs) | `non_bg >= 0.002`, `stddev >= 1.0` |
| `.step`, `.stp` | `step` | `STEP` | `occt` | stdin (`-`) | `non_bg >= 0.002`, `stddev >= 1.0` |
| `.stl` | `stl` | `STL` | `native` | stdin (`-`) | `non_bg >= 0.002`, `stddev >= 1.0` |
| `.obj` | `obj` | `OBJ` | `native` | stdin (`-`) or staged dir (`mtllib` / `.mtl`) | `non_bg >= 0.002`, `stddev >= 1.0` |
| `.fcstd` | `fcstd` | `FCStd` | `occt` | stdin (`-`) | `non_bg >= 0.002`, `stddev >= 1.0` |
| `.ifc` | `ifc` | `IFC` | `webifc` | stdin (`-`) | `non_bg >= 0.002`, `stddev >= 1.0` |
| `.las`, `.laz` | `pointcloud` | `LAS` | `pdal` | staged dir (PDAL non-streaming) | `non_bg >= 0.0002`, `stddev >= 0.2` |

## Verification, previews, and diagnostics

- `verify` validates each rendered PNG directly without re-running F3D: checks
  PNG magic bytes, Pillow `load()`, exact `(width, height)`, and `ImageStat`
  stddev plus non-background pixel ratio against the format family's thresholds.
- `preview` writes `<asset>.preview.json` conforming to `image.schema.json`
  (`preview = 1`, `kind = "image"`, `summary`, `name`,
  `prompt = "f3d.render: <source> (<up>, <background>)"`, `seed = 0`,
  `width`, `height`) for the `image` viewer.
- `doctor`:
  - `quick` depth: checks `imports` (Pillow) and `f3d` (`f3d --version`).
  - `full` depth: adds `readers` (`f3d --no-config --list-readers`) and
    `render` (renders a unit STL tetrahedron via stdin/stdout and runs
    `verify_render`).

## Binary resolution and isolation

The runner resolves `f3d` in strict order:

1. `F3D_BIN` when set to an existing executable path.
2. The pinned `f3d-4.0.1-linux-x86_64` `.tar.xz` archive (**BSD-3-Clause**,
   `commercial_use = true`, `requires_acceptance = false`), unpacked once
   under `F3D_HOME` or beside the archive with a `.sha256` marker.
3. `f3d` on `PATH`.

`F3D_RENDERING_BACKEND` overrides `--rendering-backend` (default `auto`). Every
subprocess runs with `--no-config --no-cache` and isolated scratch `HOME` and
`XDG_*` directories so `~/.facet` is never touched.

## Bundled examples

- `examples/cube.toml` (`examples/cube.stl` → `cube.png`, solid `+Y`) — `facet example f3d.render --run`
- `examples/box.toml` (`examples/box.obj` → `box.png`, transparent `+Z`)
