---
name: canvas
description: A person marks up an image on an Excalidraw canvas; the agent reads the marks back as data.
---
# canvas

Open any image on an Excalidraw canvas so a person can mark it up, then
read the person's marks back as data. Two capabilities: `canvas.review`
serves the page and waits for the person; `canvas.marks` reads one round
of the review file as marks. The runner is standard library only; the
editor weight lives in `vendor/`.

## When to use

- When a person should point at regions of an image instead of
  describing them: open `canvas.review`, let them draw arrows, lines,
  text, strokes and shapes over the image, then read `canvas.marks`.
- When the marks of one round must reach the agent as coordinates: the
  marks file carries every mark in the round's unit, not pixels.
- Not for image generation or editing: this package never changes the
  image, it only records what the person drew over it.
- Not for headless annotation: a review run waits for a person to press
  `Done` (or 30 idle minutes).

## Pieces

Mark up `sample.svg` and wait for the person's rounds
(`examples/review.toml`):

```toml
[inputs]
image = "sample.svg"
name = "sample"
unit = "px"
scale = 1.0
```

`name` is the base name of the assets: `sample.review.json` plus one
`sample-<round>.png` per saved round. `unit` names the measuring unit,
`scale` says how many canvas pixels one unit holds, and `origin` (default
`[0, 0]`) names the pixel that reads as 0. `theme` (default `dark`,
or `light`) names the canvas colour theme, and `y-up` (default `false`)
records `y_up = true` on every saved round so `canvas.marks` flips Y
upward for plan coordinates. `image` is optional when a
`scene` is given: pass an editable Excalidraw scene (`.excalidraw` or
`.json`, a JSON object with an `elements` list) on its own so the person
edits the vector elements directly (`examples/scene-review.toml`), or
alongside `image` to resume a prior scene over a locked background.
At least one of `image` or `scene` is required. The page speaks the
browser's language (`es` or `en`), offers `Save round`, `Done` and
`Clear` (which keeps locked elements, saved rounds and the loaded scene
elements), and the gallery shows the same server behind a `Mark up`
button on image cards. `Done` saves any unsaved marks first, so pressing
it with nothing drawn finishes with 0 rounds. Elements the loaded scene
carried keep their ids (including `ag-` ones); only newly drawn `ag-`
ids are renamed, so an `ag-` author still means the agent put it there.

Read round one of a review back as marks (`examples/marks.toml`):

```toml
[inputs]
review = "sample.review.json"
round = 1
name = "sample"
```

Drop `round` to read the last round. Pass `y-up` (`true` or `false`) to
override the round's recorded `y_up` value when needed. Every mark is
`{"id", "kind", "author", "text", "bbox", "points"}`: `kind` is `arrow`,
`line`, `text`, `stroke` or `shape`; `author` is `agent` when the id
starts with `ag-` and `person` otherwise; `bbox` is `[[min_x, min_y],
[max_x, max_y]]`; every coordinate is `(pixel - origin) / scale` rounded
to 3 decimals (or `(origin[1] - y) / scale` for Y when `y_up` is true).
For plan sheets, pass `grid-x` and/or `grid-y` (lists of `{label, at}` in
`unit`) and optional `grid-snap` (default `0.5`) on `canvas.review`:
each axis draws one locked dashed line plus a bubble label (fitted to
the image bounds for PNG/JPEG sheets) whose ids start with `ag-grid-`,
so a save keeps them and `canvas.marks` never reports them as marks.
With a grid on the round, each mark carries `ref` (`{start, end, label}`
plus optional `start_target`/`end_target` bindings for arrows and lines
with at least two points, or `{x, y, label}` from the `bbox` midpoint
for text, shapes, strokes and single-point lines) and the payload
carries the round's `grid`; rounds without a grid keep the old shape.

## Judging the result

A review file parses as `{"image", "rounds"}` (`"scene"` too when the
review loaded one, `"image"` is `null` for a scene-only review) with at
most the newest 20 rounds, each round carrying its `unit`, `scale`,
`origin`, `elements` and `png`. `verify` passes it when at least one of
`image` or `scene` names a file and every named PNG sits beside it, and
passes a marks file when it holds a unit and a marks list. A round with
no marks still counts: the person saved the scene as they saw it.

## Pitfalls

- A review run blocks until the person presses `Done`: never run it in a
  headless pipeline, and never wrap it in a timeout shorter than the
  person's session.
- `Clear` empties only the unsaved marks: marks from saved rounds stay on
  the canvas until the person deletes them in the editor.
- Element ids starting with `ag-` are the agent's: the page and the
  server rename the person's colliding ids to `m-…`, so an `ag-` author
  always means the agent put it there.
- The CJK `Xiaolai` font set is not vendored: CJK text falls back to the
  system fonts instead of reaching the network.
- `origin` is a canvas pixel, not a unit value: `[10, 20]` makes that
  pixel read as `(0, 0)` before `scale` divides the rest.
