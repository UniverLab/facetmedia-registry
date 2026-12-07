# canvas

User-facing notes for the `canvas` package: `canvas.review` (marking up an image in the browser) and `canvas.marks` (reading one saved round back as data).

## Theme (`theme`)

`canvas.review` opens in dark mode by default — both the Excalidraw canvas and the top toolbar (`Save round`, `Done`, `Clear`, and the status indicator). Set `theme = "light"` in `[inputs]` when a light canvas and toolbar are preferred.

| Input | Type | Required | Default | Notes |
| --- | --- | --- | --- | --- |
| `image` | path | yes | — | PNG, JPEG, WebP or SVG, resolved relative to the piece file |
| `name` | string | yes | — | matches `^[a-z0-9][a-z0-9-]*$`; writes `<name>.review.json` and `<name>-<round>.png` |
| `unit` | string | no | `px` | unit the marks are reported in |
| `scale` | number | no | `1` | canvas pixels per unit, above zero |
| `origin` | array | no | `[0, 0]` | `[x, y]` canvas pixel that reads as `0` |
| `theme` | enum | no | `dark` | `dark` or `light` |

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

## `Done`, auto-save, and empty rounds

- **Auto-save on `Done`:** Pressing `Done` checks for any unlocked, non-deleted marks drawn since the last saved round. When unsaved marks exist, `Done` saves a new round (`<name>.review.json` and `<name>-<round>.png`) automatically before closing the session. If saving fails, the status bar shows the error and the session stays open so marks are not lost.
- **Empty rounds:** Pressing `Done` with nothing drawn (and no saved rounds) finishes the session with `rounds: []` in `<name>.review.json`.

## Verification

`verify` passes `<name>.review.json` when it parses as JSON, holds at most 20 rounds, and names PNGs that sit beside it:

- When `rounds` is empty (`[]`), `verify` passes with `rounds: 0` and `last_round: null` (`None` in Python).
- When rounds are present, `verify` reports `rounds` and `last_round` as the last saved round number.
