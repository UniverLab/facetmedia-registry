# canvas examples

Two pieces, one per capability. Run them with
`facet run canvas.review examples/review.toml` and
`facet run canvas.marks examples/marks.toml`.

- `sample.svg` — the image the person marks up. Plain shapes in the
  UniverLab palette, 320 by 240 pixels.
- `review.toml` (`canvas.review`) — opens `sample.svg` on the review
  page and waits for the person. `name = "sample"` writes
  `sample.review.json` plus one `sample-<round>.png` per saved round.
  `unit` and `scale` default to the pixel itself; `origin` defaults to
  the top-left pixel.
- `sample.review.json` — a two-round review in the shape a review run
  writes, so the marks piece runs without waiting for a person. Round
  one holds an arrow (the person's) and a text (the agent's, id
  `ag-note-1`); round two a stroke and a rectangle. Its `png` names are
  the files a real run writes beside it.
- `marks.toml` (`canvas.marks`) — reads round one of
  `sample.review.json` back as `sample.marks.json`, the person's marks
  as data. Drop `round` to read the last round instead.
- `sample.excalidraw` — an editable Excalidraw scene with two agent
  elements (`ag-box-1`, `ag-note-1`).
- `scene-review.toml` (`canvas.review`) — opens `sample.excalidraw` on
  its own without a background image, so the person edits the vector
  elements directly.
