---
name: bob
description: Experimental CPU path-traced stills and animations from Sculta-Pipe scripts with the pinned Bob 1.3 engine (Linux x86_64 only).
---

# bob

Experimental. Bob 1.3 is pinned because the project is a week old and publishes
several versions a day. Linux x86_64 only; CPU only.

## When to use

- A watertight 3D part shown as a path-traced still with a turning animation.
- Not for a GPU render, not for other platforms, not for a final product shot.

## Pieces

`capability = "bob.render"` with `script` (a `.pipe` file), `name`, optional
`frames` (1..240, default 24), `fps` (1..60, default 24), `format` (`gif` or
`y4m`, default `gif`) and `size` (`WxH`, at most 8192x4096).

The script language is documented by the engine itself: `bob spec` lists its
topics for the pinned v1.3 binary. Read those topics before writing a new
script rather than guessing function names; an unknown function is refused
with `see bob spec` in the error.

Numbers are in script units: `units("mm")`, `"cm"`, `"m"` or `"in"`. A
script with no `units(...)` line is in metres.

## Judging the result

- `run` answers `<name>.png` and `<name>.gif` (or `.y4m`), both required.
- `verify` passes only when every part is watertight, the PNG matches a fresh
  render of the same script, and the frame count of the animation equals the
  record's `frames`.
- `preview` writes `<name>.png.preview.json` with the still's volume, box and
  faces in mm³ and mm.

## Pitfalls

- A cutter must pass right through the solid it cuts; a cutter that stops
  inside it leaks.
- Parts touching only along an edge are not watertight: the run refuses and
  names the part.
- An unsupported unit (anything but mm, cm, m or in) refuses before the engine
  starts.
- The engine is experimental: a run may fail on a version the pin does not
  match. Check with `doctor`; fix with `facet pull bob`.
