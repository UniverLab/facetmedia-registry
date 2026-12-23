---
name: cad
description: 3D parts, 2D plans and printable plan sheets from CadQuery or ezdxf, verified by volume, bbox, DXF audit and PDF page size.
---
# cad

Run your own CadQuery or ezdxf script inside the package environment and get
CAD assets back, checked: `cad.solid` executes a CadQuery script and writes
`<name>.step`, `<name>.stl` and `<name>.svg`, plus the optional `<name>.glb`
the script writes (the `cad` kind, shown in the
CAD viewer); `cad.drawing` executes an ezdxf script and writes `<name>.dxf`,
`<name>.svg` and `<name>.png`; `cad.sheets` turns one layered DXF into
printable plan sheets (`<name>.pdf` plus `<name>-<n>.png` at 150 dpi, shown in
the document viewer); `cad.extrude` turns the closed wall polylines of a
layered DXF into a metre model (`<name>.obj`, `<name>.mtl`, `<name>.json` and
a shaded `<name>.view.png`, shown in the CAD viewer). The part is verified by
volume and bounding box; the plan by a clean DXF audit and its layers; the
sheets by PDF page count/mm size and 150 dpi PNG dimensions; the model by a
re-read OBJ that must be closed, non-degenerate and, without `window` levels
or openings, within 0.1 % of area × height. CPU only.

The script is the input and the source of truth: facet runs it unchanged, as
`<env python> -I <script> <out_dir>/<name>`, and the script writes its files
to `sys.argv[1]` plus the extension. In `cad.drawing`, optional `dxf` is
also passed as `sys.argv[2]` and `FACET_BASE_DXF`, and optional `inputs` are
passed in `FACET_INPUTS` (`os.pathsep`-separated); both are recorded in
`provenance.inputs`.

## When to use

- A part or a plan that must be exact and versionable: the geometry lives in
  a script you can diff, review and re-run, not in a GUI session.
- `cad.solid` for 3D: a bracket, a spacer, an enclosure — STEP for CAD, STL
  for printing, a line view to look at.
- `cad.drawing` for 2D: a floor plan, a drill template, a panel layout —
  DXF for CAD, SVG and PNG to look at.
- `cad.sheets` for plotting: turning one layered DXF into scaled, paper-sized
  plan sheets (`<name>.pdf` and `<name>-<n>.png`), one sheet per layer state
  or explicit layer list, with a title block. See `references/sheets.md` for
  states, scale refusal and `fit`.
- Not for FreeCAD or Blender modelling (out of scope for v0.1), and not for
  passing parameters into the script: to change the part, change the script.

## Pieces

The lab's L bracket with its volume pinned (`examples/bracket.toml`):

```toml
[inputs]
script = "bracket.py"
name = "bracket"
expect-volume-mm3 = 20805
```

Its script skeleton — place features in absolute coordinates and write to
the stem the runner passes:

```python
import sys
from pathlib import Path

import cadquery as cq

part = cq.Workplane("XZ").polyline([(0, 0), (60, 0), (60, 5), (0, 5)]).close().extrude(-40)
# Holes in absolute coordinates, one cylinder per hole, then cut:
# hole = cq.Solid.makeCylinder(3.25, 15, cq.Vector(45, 20, -5), cq.Vector(0, 0, 1))
# part = part.cut(hole)

out = Path(sys.argv[1])
cq.exporters.export(part, str(out.with_suffix(".step")))
```

A 6 × 4.5 m study plan with its layers pinned
(`examples/floor-plan.toml`):

```toml
[inputs]
script = "floor-plan.py"
name = "floor-plan"
expect-layers = [
  { layer = "walls" },
  { layer = "openings" },
  { layer = "furniture" },
  { layer = "dimensions" },
  { layer = "labels" },
]
```

Its script skeleton:

```python
import sys
from pathlib import Path

import ezdxf

doc = ezdxf.new("R2018", setup=True, units=6)  # 6 = metres
doc.layers.add("walls")
msp = doc.modelspace()
msp.add_lwpolyline([(0, 0), (6, 0), (6, 4.5), (0, 4.5)], close=True, dxfattribs={"layer": "walls"})

out = Path(sys.argv[1])
doc.saveas(out.with_suffix(".dxf"))
```

Run a piece with `facet run cad.solid <piece.toml> --out build/`; without
`--out` the assets land in the piece's directory. The runner completes what
the script leaves out (a missing STL, SVG or PNG view), so writing only the
required file is fine.

Two printable sheets from the layered `examples/plan-layers.py` drawing
(`examples/sheets-demo.toml`):

```toml
capability = "cad.sheets"

[inputs]
dxf = "plan-layers.dxf"
name = "sheets-demo"
project = "Estudio 5x4"

[[inputs.sheets]]
state = "architectural"
scale = 50
paper = "A2"
orientation = "landscape"
title = "Planta arquitectonica"
code = "A-01"
dim-layers = ["A-COTAS"]

[[inputs.sheets]]
state = "site"
scale = 200
paper = "A3"
orientation = "landscape"
title = "Planta de implantacion"
code = "C-01"
fit = true
```

## Extruded models (`cad.extrude`)

`cad.extrude` reads one layered DXF (`dxf`) and writes `<name>.obj` (one `o`
object, one `usemtl <layer>` per layer), `<name>.mtl`, `<name>.json` (per-layer
polygon count, area, volume and bounds in metres) and `<name>.view.png` (a
1200 px shaded isometric). Inputs are `dxf`, `name`, `levels` and `openings`;
there is no script — the DXF is the input.

- A level is `{ layer, z0, z1, window? }`: it extrudes the closed polylines of
  `layer` between `z0` and `z1` metres. With `window = [x0, y0, x1, y1]` only
  polygons whose centroid lies inside get that level; the first matching
  window wins, and an item without `window` is the fallback layer default.
- An opening is `{ layer, sill, head }`: each closed polyline on `layer` is a
  hole through the walls it overlaps between `sill` and `head`. Each wall
  prism is built in three slabs — full region below `sill`, region minus the
  openings between `sill` and `head`, full region above `head` — so jambs,
  sill and head faces stay closed. An opening that overlaps no wall is ignored
  with a warning.
- Region rule: closed polylines of one layer are unioned where they overlap
  without containment (touching wall segments become one solid, no coplanar
  faces), then depth decides — even depth is solid, odd depth is a hole in
  its parent. A partition inside a wall's inner ring is covered by outer,
  inner and itself, so it is solid again; open polylines, other entity types
  and degenerate rings are ignored and counted in `warnings`.
- `$INSUNITS` must be a known unit; coordinates and windows are metres. Bad
  `z1 <= z0`, `head <= sill` or an unknown unit is `invalid_input`.

The bundled demo `examples/extrude-demo.toml` extrudes the walls, door and
window drawn by `examples/plan-layers.py`:

```toml
capability = "cad.extrude"

[inputs]
dxf = "plan-layers.dxf"
name = "extrude-demo"
levels = [ { layer = "A-MUROS", z0 = 0.0, z1 = 3.0 } ]
openings = [
  { layer = "A-PUERTAS", sill = 0.0, head = 2.1 },
  { layer = "A-VENTANAS", sill = 0.9, head = 2.1 },
]
```

## Model for blender

Blender reads glTF, not STEP. When the model is headed for blender, have the
script also export an `Assembly` to `<out>.glb` in millimetres, Y-up, with
one named element per piece. A scene script dresses each piece by the start
of its element name; the study example uses `muros`, `piso`,
`vidrio-*`, `cama`, `almohada`, `mesa` and `sillas` (see the blender skill's
`examples/study/`):

```python
import cadquery as cq

assembly = cq.Assembly(name="study")
assembly.add(muros, name="muros")
assembly.add(losa, name="losa")
assembly.export(str(out.with_suffix(".glb")))
```

facet keeps the `<name>.glb` the script writes as one more asset of the
piece; it never generates one itself.

## Judging the result

- Set `expect-volume-mm3` (with `volume-rel-tol`, default 0.1 %),
  `expect-bbox-mm` (one `{ x, y, z }` item — `expect-bbox-mm = [{ x = 60,
  y = 40, z = 50 }]` — with `bbox-abs-tol-mm`, default 0.01 mm), or
  `expect-solids` (default 1) so `verify` can fail: it re-imports the STEP,
  checks `isValid()`, exactly `expect-solids` solids, and the volume and
  bbox against those expectations. A wrong feature that keeps the volume
  right shows up in `expect-bbox-mm`; one that keeps both right shows up in
  the view.
- `verify` requires exactly `expect-solids` solids (default 1), so a stray
  second body (a leftover cutter, a duplicated feature) fails verification
  and names the solid count found and expected. Read the `solids` count in
  the preview and delete the extra body, or set `expect-solids` only when
  the part is intentionally made of that many bodies.
- `facet preview <name>.step` writes `solid` with `valid`, `volume_mm3`,
  `bbox_mm`, `faces`, `solids` and `holes`. To fix a misplaced feature,
  read `holes`: each has its `center_mm`, `diameter_mm` and `axis`, so a
  hole at (47, 20, 2.5) instead of (45, 20, 2.5) names the constant to
  change. Then look at the view image (`<name>.view.png`, a shaded
  isometric) — the shape is judged visually.
- A passing check is not proof the shape is right: a boolean on touching or
  near-touching faces can succeed with the wrong region kept while
  `isValid()` still passes, so after every geometry change re-read the
  volume, the bbox and the view together and ask whether all three moved
  the way the edit should have moved them.
- After every geometry change, re-render and re-read the view and compare
  it against the previous view — scalars plus a fresh look catch what
  either alone misses — and re-import the STEP to confirm the exported
  file still builds the same volume. On curved or lofted solids allow a
  wider volume drift (about a percent, not the default tenth of a percent),
  because the kernel's own measurement runs high on splines.
- For drawings, `verify` checks header units (`$INSUNITS` set and
  consistent with `$MEASUREMENT`, or exactly matching `units` when given),
  collects undefined layer, linetype and text-style references before the
  audit and fails naming them, audits the DXF with 0 errors and 0 fixes, and
  checks every `expect-layers` layer is defined. The preview's `drawing`
  carries `units`, `entities`, `layers` with entity counts and the `audit`,
  so an empty layer (0 entities) or a missing one is visible at a glance.
- Dimensions on a drawing must be measured from the geometry, never retyped:
  dimension entities reference the points on the part, so editing the model
  moves the values instead of leaving stale numbers beside changed shapes.
  A number copied by hand onto a drawing is a defect even when it happens
  to match today.
- The STL, SVG and PNG views pass when they parse: a corrupt mesh or view
  fails `verify` even when the STEP or DXF is perfect.
- For `cad.sheets`, `verify` reopens `<name>.pdf` with `pypdf` (page count
  equals the number of sheets and every page matches its paper size within
  0.5 mm) and checks each `<name>-<n>.png` pixel size at 150 dpi. Look at
  the PNGs and check `scale_asked` vs `scale_used` in the receipt when
  `fit = true`.
- For machines with real dimensions, get the real numbers first — bore,
  stroke, tooth count, link lengths — and define each once as a constant
  that every part, drawing and expectation reads. Check at least one
  derived number by hand before delivering: 32 teeth at module 4 mm give a
  128 mm pitch diameter, whose half circumference is a 201 mm rack stroke.

## Pitfalls

- Break `MTEXT` lines with `\P`, never `\n` — see references/drawing.md.
- Place holes and features in **absolute coordinates** (a
  `cq.Solid.makeCylinder` at a known point, then `cut`): a hole positioned
  relative to a face that shifts does not change the volume, so nothing
  betrays it — the lab's rule after measuring the bracket by hand. More
  generally, a selector that matches nothing, or more than intended, builds
  the wrong part without an error: prefer stable references (`.tag()` and
  workplanes built from tags) for anything positioned off other features,
  and keep the absolute-coordinate rule for holes.
- Round edges before joining, not after: put broad fillets on the
  primitives first, and after a boolean only round by naming an explicit
  point near the edge (`NearestToPointSelector`). A wide selector such as
  "all vertical edges" run after a union or cut is the most common kernel
  crash, because it catches small edges the boolean created.
- The kernel's common failures have known fixes — an error catalogue with
  one-line repairs lives in references/failures.md; read the matching row
  before restructuring a script around a traceback.
- Mind the extrusion direction: an `XZ` workplane extrudes toward `-Y`, so
  a feature drawn on it grows the opposite way from a first guess, and a
  detached-looking solid is usually this sign error. Never place a part by
  reading `bounding_box()` off curved or lofted geometry either: it can
  report several times too wide, so use it to check size, not position.
- Start every script with a named parameters block — lengths in
  millimetres, each with its unit, derived values computed below it, one
  function per feature — and keep literal numbers out of the body. When a
  dimension mates with something real, look it up (a datasheet, two
  agreeing sources), write the source beside the parameter, and mark
  estimates as estimates so a guess never poses as a specification.
- Save STEP as `.step`, never `.stp`: the exporter can silently write
  nothing under the short extension. Never call `show()` (or import a
  viewer) in a script either: it hangs with no display, and facet always
  runs headless with `-I`.
- For drawings, name the unit in the file and in the piece: set `$INSUNITS`
  and `$MEASUREMENT` in the script and declare `units` when the drawing has a
  known scale. `verify` requires `$INSUNITS` to be set and consistent with
  `$MEASUREMENT` (or to match `units` exactly when given), so a drawing at
  the wrong or unset scale fails instead of passing. Define every layer,
  linetype and style the file references: `verify` collects undefined
  references before the audit and fails naming them, and the audit must stay
  at 0 errors and 0 fixes.
- Drawing practice that survives real shops lives in
  references/drawing.md: layers carry machine intent (cut vs marking),
  machine-read text goes down as outlines, cut profiles stay closed with no
  duplicates, the model is framed for whoever opens the file next, and a
  current-version file uses that version's entity set.
- The script runs with the caller's rights, exactly as `uv run` would: it
  is your code, chosen by you, and facet does not sandbox it further.
- A missing host library (the GL/X stack the OCP kernel links against)
  shows up in `facet doctor cad` as a failed `cadquery` check, with the fix
  `sudo apt install libgl1 libx11-6`.
- The first `facet pull cad` downloads about 560 MB (cadquery-ocp and VTK
  are the bulk; unpacked the environment is about 5 GB); later runs are
  offline.
- Keep the script beside the piece: `inputs = [script]` (plus any declared
  `dxf` and `inputs` in `cad.drawing`) hashes it into every record, so the
  record names every file that made the part or plan.
- Where facet differs from common public advice: broad-fillet-last is the
  popular rule, but facet rounds primitives first because wide selectors
  after booleans are the top crash source. `verify` requires exactly
  `expect-solids` solids (default 1), so set `expect-solids` when a part is
  intentionally multi-body and read the count in the preview either way.
  `verify` also checks DXF header units and fails on undefined layer,
  linetype and text-style references before the audit, so declare `units`
  and keep every referenced table entry defined.

## Layer standard

`cad.drawing` scripts may `from facet_lib import archdraw` (the package
declares `uses = ["archdraw"]`). `archdraw.LAYERS` is the architectural layer
standard: each name maps to `(aci_color, lineweight_hundredths_mm, linetype,
description)`. `archdraw.PLAN_STATES` maps `site`, `architectural`,
`structural`, `roof`, `plumbing` and `electrical` to the layers on in that
state. The helpers are `new_drawing()`, `ensure_layers(doc)`, `mtext(...)`,
`wall_rings(...)` and `chain_dimensions(...)`; see references/drawing.md for
the full table and signatures.

Layers outside the standard are allowed — the standard is a convention, not a
schema — but using it keeps drawings consistent across sessions. The small
`examples/plan-layers.py` piece draws a room on it:

```toml
[inputs]
script = "plan-layers.py"
name = "plan-layers"
units = "m"
expect-layers = [
  { layer = "A-MUROS" },
  { layer = "A-COTAS" },
  { layer = "A-TEXTOS" },
]
```

- In `cad.sheets`, never expect the runner to silently rescale or grey out
  layers on its own: by default an overflowing sheet is refused naming the
  widest entity's layer and handle, the mm size needed and the largest fitting
  scale in `1..2000` (set `fit = true` to rescale); `color` defaults to `mono`
  (black, with `grey` or `colour` available at piece or per-sheet level) and
  only layers listed in `dim-layers` are greyed; `$INSUNITS` must be set to a
  known unit (`in`, `ft`, `mm`, `cm`, `m`); and no north arrow is drawn unless
  `C-NORTE` in the DXF holds one. See `references/sheets.md`.
- Sources for the practices above — one row per source, with what was taken
  from it — are listed in references/sources.md.
