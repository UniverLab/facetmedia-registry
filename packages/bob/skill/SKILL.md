---
name: bob
description: PBR path-traced stills and light animations on CPU with the experimental Bob engine, Linux x86_64 only.
---
# bob

Write a short Sculta-Pipe script and get path-traced CAD assets back, checked:
`bob.render` feeds your pipe script to the pinned Bob engine (pure CPU
path-tracing, no GPU anywhere) and writes `<name>.png` (the PBR still) plus
`<name>.gif` or `<name>.y4m` (the light animation, `frames` frames, `format`
picks the container) with the `cad` kind, shown in the CAD viewer. Every run
lints first (`bob lint --json`) and refuses to ship a part with lint errors
or zero solids; verify re-checks the geometry through `--json` with no
Blender import; preview shapes the still into the `cad` preview document.

Bob is experimental and Linux x86_64 only: every piece must pass
`experimental = true`, and any other platform is refused even then. The pipe
script is the input and the source of truth: facet feeds its bytes to
`bob render` on stdin (`--still` for the PNG, `--anim --frames N --format`
for the animation), and records the script path in `provenance.inputs`.

## When to use

- A path-traced still or a short light animation of a part that must be exact and versionable: the geometry lives in a pipe expression you can diff, review and re-run, not in a GUI session.
- `bob.render` for PBR preview frames on CPU: a bracket still plus a turntable GIF or Y4M, checked by lint before a pixel renders.
- Millisecond geometry checks when a heavier kernel (FreeCAD, Blender) would take seconds to boot: lint reads the pipe as JSON, no Blender import.

## Pieces

- `script`: the Sculta-Pipe source (a `.pipe` file), e.g. `bracket = box(60, 40, 5)`.
- `name`: asset base name, `^[a-z0-9][a-z0-9-]*$`; writes `<name>.png` (required) plus `<name>.gif` or `<name>.y4m` (required).
- `experimental`: opt-in with no default; must be `true` or every verb refuses. Bob is experimental and Linux x86_64 only.
- `frames` (default 24, 1–240): light animation frames; `format` (`gif` | `y4m`, default `gif`): the animation container.
- Units are millimetres: Bob declares the model unit in the render receipt.

## Judging the result

- The still shows the part path-traced from the default camera; the animation orbits the key light across `frames` frames.
- `valid` plus the solid count, `volume_mm3`, `bbox_mm` and `faces` repeat on every asset; verify fails shut on lint errors, zero solids or an unparsable container.
- The engine is deterministic: the same pipe yields the same pixels, so re-runs only differ when the script does.

## Pitfalls

- The still and the animation are both required: a missing `<name>.png` or `<name>.gif`/`<name>.y4m` fails the run.
- Experimental means experimental: without `experimental = true` every verb refuses, and macOS, Windows and ARM64 are refused even with it.
- CPU only by design; there is no GPU flag to set and no host GL library to install, unlike kernel CAD.
- Engine not found means `facet pull bob` (experimental) or `BOB_EXE` pointing at a `0.1.0+` binary; the runner never touches `~/.facet`.
