# canvas

A person marks up any image on an Excalidraw canvas; the agent reads the
person's marks back as data. `facet run canvas.review` starts a small
loopback server, prints its address and opens the browser: the image sits
locked at its pixel size behind an Excalidraw editor, the person draws,
presses `Save round` per round and `Done` to finish. `facet run
canvas.marks` then reads one round back as `{"id", "kind", "author",
"text", "bbox", "points"}` marks in the round's unit.

It belongs to the **`image`** facet and writes the **`text`** kind, so a
review file and a marks file both show through the generic viewer. The
editor weight lives in this package, not in the core: `vendor/` holds the
prebuilt editor and its fonts, and the runner itself is standard library
only.

## Pieces

`canvas.review` — open an image for a person to mark up:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `image` | path | yes | — | PNG, JPEG, WebP or SVG, resolved relative to the piece file |
| `name` | string | yes | — | matches `[a-z0-9][a-z0-9-]*`; writes `<name>.review.json`, `<name>-<round>.png` |
| `unit` | string | no | `px` | unit the marks are reported in |
| `scale` | number | no | `1` | canvas pixels per unit, above zero |
| `origin` | array | no | `[0, 0]` | the `[x, y]` canvas pixel that reads as 0 |
| `theme` | enum | no | `dark` | canvas colour theme: `dark` or `light` |

The run prints the session address and waits until the person presses
`Done` or the server has been idle for 30 minutes. Every saved round
lands in `<name>.review.json` (`image`, `rounds` with `round`,
`saved_at`, `unit`, `scale`, `origin`, `elements`, `png`), at most the
newest 20 rounds, plus one `<name>-<round>.png` each. The page offers
`Save round`, `Done` and `Clear` (which empties only the unsaved marks),
in English or Spanish after the browser's language. The page opens in
the `dark` theme unless `theme = "light"`; `Done` saves any unsaved
marks first, and pressing `Done` with nothing drawn finishes with
0 rounds.

`canvas.marks` — read one round back as data:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `review` | path | yes | — | a `canvas.review` `<name>.review.json` |
| `round` | integer | no | the last | 1-based round to read |
| `name` | string | yes | — | matches `[a-z0-9][a-z0-9-]*`; writes `<name>.marks.json` |

Each mark is `{"id", "kind", "author", "text", "bbox", "points"}` where
`kind` is `arrow`, `line`, `text`, `stroke` or `shape`, `author` is
`agent` when the id starts with `ag-` and `person` otherwise, `bbox` is
`[[x0, y0], [x1, y1]]` from the element's box (or its points offset by
`x` and `y` for arrows, lines and strokes), and every coordinate is
`(pixel - origin) / scale` rounded to 3 decimals.

The gallery shows a `Mark up` button on every image card while this
package is installed: it starts the same server beside the asset and
writes `<asset>.review.json` plus the round PNGs there.

## Verification and doctor

`verify` passes a review file when it parses, holds at most 20 rounds and
names PNGs that sit beside it (an empty `rounds` list passes with
`rounds: 0, last_round: None`); a marks file when it holds a unit and a
marks list; a PNG when it starts with the PNG magic. `preview` writes the
generic preview (`rounds` over which image, how many marks in which unit).
`doctor` checks the vendored editor at `quick` depth and serves one
throwaway round at `full` depth.

## The editor and its licences

`vendor/` is built by `scripts/build-canvas-editor.mjs` (run from the
repo root with the registry's pinned node, 22.21.0):

```
node packages/canvas/scripts/build-canvas-editor.mjs
```

It installs the exact pinned dependencies
(`@excalidraw/excalidraw` 0.18.1, `react` and `react-dom` 18.3.1,
`esbuild` 0.28.2) into a throwaway directory, bundles the review entry
with the pinned esbuild, copies the prebuilt editor files, keeps only
the `en` and `es` locale chunks, vendors every editor font except the
13 MB CJK `Xiaolai` set, points the editor's CDN fallback at loopback so
a missing asset fails closed, and writes `vendor/BUILD.json` with the
versions. The committed `vendor/` stays at most 6 MB.

The editor bundle requests nothing from another host: the page sets
`window.EXCALIDRAW_ASSET_PATH` to the server's own `/vendor/assets/`,
and every editor, locale, font and worker file is served from there.
(Embedding a third-party URL — a tweet, a video — would still load that
page's content; that is the person's embed, not the editor.)

Licences, with their texts beside the fonts in
`vendor/assets/fonts/`:

| Subject | Licence | Text |
|---|---|---|
| Excalidraw 0.18.1 | MIT | `MIT-Excalidraw.txt` |
| react, react-dom 18.3.1 | MIT | `MIT-React.txt` |
| Assistant, Cascadia Code, Excalifont, Liberation Sans, Lilita, Nunito, Virgil | SIL Open Font License 1.1 | `OFL-<family>.txt` |
| Comic Shanns | MIT | `MIT-ComicShanns.txt` |
