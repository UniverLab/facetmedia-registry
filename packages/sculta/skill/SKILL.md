---
name: sculta
description: Watertight 3D parts from Sculta-Pipe scripts with the pinned Sculta engine, checked by lint, volume and bbox.
---
# sculta

Write a short Sculta-Pipe script and get CAD assets back, checked:
`sculta.model` feeds your pipe script to the pinned Sculta engine (pure Rust,
CPU only, no GPU anywhere) and writes `<name>.step` (AP214 analytic B-rep),
`<name>.glb`, `<name>.stl`, `<name>.obj` and `<name>.svg` (the `cad` kind,
shown in the CAD viewer). Every run lints first (`sculta lint --json`) and
refuses to ship a part with lint errors or zero solids; verify re-checks the
STEP's AP214 magic with the expected solid count, volume and bounding box;
preview renders the quad 4-view PNG and the dimensioned SVG blueprint in
milliseconds.

The pipe script is the input and the source of truth: facet feeds its bytes
to `sculta eval --strict --scene` on stdin, once per artifact (`--out` for
meshes, `--draw` for the SVG blueprint, `--render --view quad` for the
preview), and records the script path in `provenance.inputs`.

## When to use

- A watertight part or bracket that must be exact and versionable: the
  geometry lives in a pipe expression you can diff, review and re-run, not in
  a GUI session.
- `sculta.model` for 3D: a bracket, a spacer, an enclosure — STEP for CAD,
  STL for printing, GLB for viewing, OBJ for downstream tools, SVG to look at.
- Millisecond 4-views when a heavier kernel (CadQuery, FreeCAD, Blender)
  would take seconds to boot.

## Pieces

- `script`: the Sculta-Pipe source (a `.pipe` file), e.g.
  `bracket = box(60, 40, 5) | cut(cyl(3.25, 5))`. Primitives compose with
  `|` (`cut`, `union`, `intersect`); `def name(p1, p2=default) = expr`
  macros and `[... for i in range(n)]` comprehensions keep parts parametric;
  prefix throwaway cutters with `_` so they never pollute multi-part exports.
- `name`: asset base name, `^[a-z0-9][a-z0-9-]*$`; writes `<name>.step`
  (required) plus `<name>.glb`, `<name>.stl`, `<name>.obj`, `<name>.svg`.
- `expect-volume-mm3` / `volume-rel-tol` (default 0.001), `expect-bbox-mm`
  (`[{x, y, z}]`) / `bbox-abs-tol-mm` (default 0.01), `expect-solids`
  (default 1): verify fails when the measured part drifts past them.
- Units are millimetres: Sculta declares the model unit in the STEP header.

## Judging the result

- The preview's quad 4-view shows the part from four sides; the blueprint
  SVG carries the dimensions.
- `valid` plus the solid count, `volume_mm3`, `bbox_mm` and `faces` repeat on
  every asset; verify fails shut on lint errors, non-AP214 STEP, zero solids
  or tolerance drift.
- The engine is deterministic: the same pipe yields the same watertight
  solid, so re-runs only differ when the script does.

## Pitfalls

- The STEP is required and the other four formats are optional but reported:
  a missing `<name>.step` fails the run, a missing GLB/STL/OBJ/SVG only drops
  that asset.
- Multi-part scenes need `--scene` semantics: prefix helpers with `_`, or a
  later export sees only the last modified part.
- CPU only by design; there is no GPU flag to set and no host GL library to
  install, unlike kernel CAD.
- Engine not found means `facet pull sculta` (or `SCULTA_EXE` pointing at a
  `0.4.7+` binary); the runner never touches `~/.facet`.
