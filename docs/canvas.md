# canvas

User-facing notes for the `canvas` package: `canvas.review` (marking up an image in the browser) and `canvas.marks` (reading one saved round back as data).

## Theme (`theme`)

`canvas.review` opens in dark mode by default — both the Excalidraw canvas and the top toolbar (`Save round`, `Done`, `Clear`, and the status indicator). Set `theme = "light"` in `[inputs]` when a light canvas and toolbar are preferred.

| Input | Type | Required | Default | Notes |
| --- | --- | --- | --- | --- |
| `image` | path | no | — | PNG, JPEG, WebP or SVG, resolved relative to the piece file; at least one of `image` or `scene` is required |
| `scene` | path | no | — | editable Excalidraw scene (`.excalidraw` or `.json`: a JSON object with an `elements` list and, when present, a `files` dict) loaded onto the canvas |
| `name` | string | yes | — | matches `^[a-z0-9][a-z0-9-]*$`; writes `<name>.review.json` and `<name>-<round>.png` |
| `unit` | string | no | `px` | unit the marks are reported in |
| `scale` | number | no | `1` | canvas pixels per unit, above zero |
| `origin` | array | no | `[0, 0]` | `[x, y]` canvas pixel that reads as `0` |
| `theme` | enum | no | `dark` | `dark` or `light` |
| `y-up` | boolean | no | `false` | when `true`, records `y_up = true` on every saved round so `canvas.marks` flips Y upward for plan coordinates |

Example piece with light mode selected:

```toml
capability = "canvas.review"

[inputs]
image = "sample.svg"
name = "sample"
unit = "px"
scale = 1.0
theme = "light"
```

- Values other than `dark` and `light` are refused (`theme is <value>: dark or light`).
- The gallery `Mark up` tool also opens in `dark` mode by default.
- The review run records `"theme"` in the asset `params`.

## Editable scenes (`scene`)

Omit `image` for a scene-only review: the person edits the loaded vector elements directly. Pass both `image` and `scene` to resume a prior scene over a locked image background (the scene elements stay editable; the image stays locked).

```toml
capability = "canvas.review"

[inputs]
scene = "sample.excalidraw"
name = "sample"
```

- A scene file must exist, end in `.excalidraw` or `.json`, and parse as a JSON object with an `elements` list (`files`, when present, must be an object); anything else refuses the review. Running with neither `image` nor `scene` is refused (`a review needs an image, a scene, or both`).
- The review file records `"image"` (the image filename, or `null` for a scene-only review) and `"scene"` (the scene filename, only when a scene was loaded).
- `Clear` removes only newly drawn unsaved marks: locked elements, saved rounds, and the loaded scene elements stay.
- Elements the loaded scene carried keep their ids (including `ag-` ones); only newly drawn `ag-` person ids are renamed to `m-…`, so an `ag-` author in `canvas.marks` still means the agent put it there.

## `Done`, auto-save, and empty rounds

- **Auto-save on `Done`:** Pressing `Done` checks for any unlocked, non-deleted marks drawn since the last saved round. When unsaved marks exist, `Done` saves a new round (`<name>.review.json` and `<name>-<round>.png`) automatically before closing the session. If saving fails, the status bar shows the error and the session stays open so marks are not lost.
- **Empty rounds:** Pressing `Done` with nothing drawn (and no saved rounds) finishes the session with `rounds: []` in `<name>.review.json`.

## Y-up plan coordinates (`y-up`)

By default, canvas Y increases downward from `origin` (`(y - origin[1]) / scale`). For plan sheets whose coordinate space has Y increasing upward, set `y-up = true` on `canvas.review` or override it on `canvas.marks`:

| `canvas.marks` input | Type | Required | Default | Notes |
| --- | --- | --- | --- | --- |
| `review` | path | yes | — | review file from `canvas.review` (`<name>.review.json`) |
| `round` | integer | no | last round | 1-based round to read |
| `name` | string | yes | — | matches `^[a-z0-9][a-z0-9-]*$`; writes `<name>.marks.json` |
| `y-up` | boolean | no | round's `y_up` | when `true`, Y increases upward from `origin`; overrides the round's `y_up` when provided |

- `canvas.review` records `"y_up"` (`true` or `false`) on every saved round.
- When `y-up` is omitted on `canvas.marks`, it inherits the picked round's `"y_up"` (or `false` if the round has none). Passing `y-up = true` or `y-up = false` overrides the round value.
- When effective `y_up` is `true`, Y coordinates are `(origin[1] - y) / scale` rounded to 3 decimals, `bbox` stays ordered `[[min_x, min_y], [max_x, max_y]]`, and `<name>.marks.json` records `"y_up"`.
- A non-boolean `y-up` on `canvas.marks` is refused (`y-up is <value>: boolean`).

## Verification

`verify` passes `<name>.review.json` when it parses as JSON, names at least one of an image or a scene file, holds at most 20 rounds, and names PNGs that sit beside it:

- When `rounds` is empty (`[]`), `verify` passes with `rounds: 0` and `last_round: null` (`None` in Python).
- When rounds are present, `verify` reports `rounds` and `last_round` as the last saved round number.
