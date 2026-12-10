# Plan sheets from a layered DXF (`cad.sheets`)

`cad.sheets` turns one layered DXF drawing into printable plan sheets: one
multi-page PDF (`<name>.pdf`, pages in the order of `sheets`) and one 150 dpi
PNG per sheet (`<name>-1.png`, `<name>-2.png`, ...).

## Plan states vs explicit layers

Each item in `sheets` must set **either** `state` **or** `layers` — never both
and never neither:

- `state` selects the layers of `archdraw.PLAN_STATES`:
  - `site`: `C-TOPO-CURVAS`, `C-TOPO-MAESTRAS`, `C-TOPO-COTAS`, `C-LOTE`,
    `C-VIAS`, `C-NORTE`, `A-MUROS`, `S-CUBIERTA`, `A-PROYECCION`,
    `L-VEGETACION`, `G-ROTULO`
  - `architectural`: `A-EJES`, `A-MUROS`, `S-COLUMNAS`, `A-PUERTAS`,
    `A-VENTANAS`, `A-NIVELES`, `A-TEXTOS`, `C-NORTE`, `G-ROTULO`,
    `A-MUROS-BAJOS`, `A-PISOS`, `A-MOBILIARIO`, `A-PROYECCION`, `A-COTAS`,
    `L-VEGETACION`
  - `structural`: `A-EJES`, `S-CIMENTACION`, `S-COLUMNAS`, `S-VIGAS`,
    `A-COTAS`, `C-NORTE`, `G-ROTULO`
  - `roof`: `A-EJES`, `S-CUBIERTA`, `S-VIGAS`, `A-PROYECCION`, `A-COTAS`,
    `A-NIVELES`, `C-NORTE`, `G-ROTULO`
  - `plumbing`: base layers (`A-EJES`, `A-MUROS`, `S-COLUMNAS`, `A-PUERTAS`,
    `A-VENTANAS`, `A-NIVELES`, `A-TEXTOS`, `C-NORTE`, `G-ROTULO`) plus
    `I-HIDRAULICA`, `I-SANITARIA`
  - `electrical`: base layers plus `I-ELECTRICA`
- `layers` gives an explicit list of layer names to plot on that sheet.

Every layer not on the sheet is switched off in the DXF document before
framing and rendering. Entities on off layers are neither drawn nor counted in
the bounding box.

## Framing, scale refusal and `fit`

- Printable area: the paper size (`A4` 210×297, `A3` 297×420, `A2` 420×594,
  `A1` 594×841, `A0` 841×1189 mm, oriented `landscape` or `portrait`) minus
  10 mm margins on all four sides and a 20 mm title block strip at the bottom.
- Frame: the bounding box of entities on the sheet's active layers, or
  `window = [x0, y0, x1, y1]` in drawing units when given, centred in the
  printable area.
- Units: `$INSUNITS` must be one of `1` (in), `2` (ft), `4` (mm), `5` (cm) or
  `6` (m); any other or unset `$INSUNITS` is refused.
- Scale refusal: when `fit` is `false` (default) and the framed content does
  not fit the printable area at `1:<scale>`, the run is refused with a message
  naming the layer and entity handle that extend the box the most, the paper
  size needed in mm, and the largest fitting scale in the standard series:
  `1, 2, 5, 10, 20, 25, 50, 75, 100, 125, 150, 200, 250, 500, 750, 1000, 2000`.
- `fit = true`: when the asked scale overflows, the runner uses that largest
  fitting scale from the series instead, prints `1:<used_scale>` in the title
  block, and records both `scale_asked` and `scale_used` in the asset receipt.

## Colours, `dim-layers` and symbols

Print mode is controlled by `color` (`mono`, `grey`, or `colour`; default
`mono`) at the piece level and optionally overridden per item in `sheets`
(when omitted on a sheet, it inherits the piece-level `color`):

- `mono` (default): every visible layer is plotted black (`#000000`) with its
  own lineweight, except layers in `dim-layers` which are forced to 50% grey
  (`#808080`).
- `grey`: every visible layer is plotted in greyscale (`MONOCHROME_LIGHT_BG`),
  with `dim-layers` forced to 50% grey.
- `colour`: visible layers keep their DXF ACI/document colours, with
  `dim-layers` forced to 50% grey.

No layer is ever greyed based on the sheet title, and the receipt records each
sheet's resolved `color`, `north`, `scale_bar`, and `date` (optional piece-level
`date` defaults to today in `YYYY-MM-DD` UTC). The bottom title block prints
`project`, `title`, optional `code`, `paper`, `n/N` sheet numbering,
`1:<scale>`, and `date`. Setting `north = true` on a sheet draws a monochrome
north arrow in the upper-right corner; setting `scale-bar = true` draws a
calibrated 2-segment scale bar (25–60 mm on paper at `1:<used_scale>`) in the
lower-left of the drawing area.

## Example (`examples/sheets-demo.toml`)

Renders two sheets of the plan drawn by `examples/plan-layers.py`
(`plan-layers.dxf`): `architectural` at `1:50` on `A2` with `A-COTAS` greyed,
and `site` at `1:200` on `A3` with `fit = true`:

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
