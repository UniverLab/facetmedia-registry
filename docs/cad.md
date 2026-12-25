# cad

User-facing notes for the `cad` package: how a `cad.drawing` script uses `facet_lib.archdraw`, the architectural layer standard, the drawing helpers for plans in metres, how `cad.sheets` plots one layered DXF into scaled plan sheets, and how `cad.extrude` turns closed wall polylines into a metre OBJ model.

## Architectural layer standard

Inside a `cad.drawing` script, import the shared module with:

```python
from facet_lib import archdraw
```

`archdraw.LAYERS` maps each standard layer name to `(aci_color, lineweight_hundredths_mm, linetype, description)`. The lineweight is stored the way DXF stores it: hundredths of a millimetre.

| Layer | ACI | Lineweight | Linetype | Description |
|---|---:|---:|---|---|
| `C-TOPO-CURVAS` | 8 | 13 | CONTINUOUS | curvas de nivel y límites del terreno |
| `C-TOPO-MAESTRAS` | 8 | 25 | CONTINUOUS | curvas maestras del terreno |
| `C-TOPO-COTAS` | 8 | 13 | CONTINUOUS | cotas del terreno |
| `C-LOTE` | 1 | 35 | DASHDOT | límite del lote |
| `C-VIAS` | 8 | 18 | CONTINUOUS | vías y circulaciones del terreno |
| `C-NORTE` | 7 | 25 | CONTINUOUS | flecha y etiqueta de norte |
| `A-EJES` | 1 | 13 | DASHDOT | ejes de distribución del plano |
| `A-MUROS` | 7 | 50 | CONTINUOUS | muros en corte |
| `A-MUROS-BAJOS` | 7 | 25 | CONTINUOUS | muros bajos y antepechos |
| `A-PUERTAS` | 7 | 18 | CONTINUOUS | hojas y abatimientos de puertas |
| `A-VENTANAS` | 7 | 18 | CONTINUOUS | vanos y perfiles de ventanas |
| `A-PISOS` | 8 | 9 | CONTINUOUS | pisos y áreas transitables |
| `A-MOBILIARIO` | 8 | 13 | CONTINUOUS | mobiliario y equipamiento |
| `A-PROYECCION` | 8 | 13 | DASHED | líneas de proyección y ocultas |
| `A-NIVELES` | 7 | 18 | CONTINUOUS | niveles y cotas altimétricas |
| `A-COTAS` | 7 | 13 | CONTINUOUS | cotas lineales del plano |
| `A-TEXTOS` | 7 | 18 | CONTINUOUS | textos y rótulos del plano |
| `S-CIMENTACION` | 5 | 35 | DASHED | cimentaciones y zapatas |
| `S-COLUMNAS` | 5 | 50 | CONTINUOUS | columnas y pilotes |
| `S-VIGAS` | 5 | 35 | DASHED | vigas y elementos estructurales |
| `S-CUBIERTA` | 5 | 25 | CONTINUOUS | cubierta y estructura de techo |
| `I-HIDRAULICA` | 4 | 25 | CONTINUOUS | red hidráulica y agua potable |
| `I-SANITARIA` | 3 | 25 | DASHED | red sanitaria y drenajes |
| `I-ELECTRICA` | 2 | 18 | CONTINUOUS | red eléctrica e instalaciones eléctricas |
| `L-VEGETACION` | 3 | 13 | CONTINUOUS | vegetación y áreas verdes |
| `G-ROTULO` | 7 | 25 | CONTINUOUS | rótulo y carátula del plano |

Layers outside the standard are allowed; the standard keeps drawings consistent across sessions, it does not reject extra layer names.

`archdraw.PLAN_STATES` names the layers to show for each plan state; every other standard layer stays off:

| State | Layers on |
|---|---|
| `site` | `C-TOPO-CURVAS`, `C-TOPO-MAESTRAS`, `C-TOPO-COTAS`, `C-LOTE`, `C-VIAS`, `C-NORTE`, `A-MUROS`, `S-CUBIERTA`, `A-PROYECCION`, `L-VEGETACION`, `G-ROTULO` |
| `architectural` | `A-EJES`, `A-MUROS`, `S-COLUMNAS`, `A-PUERTAS`, `A-VENTANAS`, `A-NIVELES`, `A-TEXTOS`, `C-NORTE`, `G-ROTULO`, `A-MUROS-BAJOS`, `A-PISOS`, `A-MOBILIARIO`, `A-PROYECCION`, `A-COTAS`, `L-VEGETACION` |
| `structural` | `A-EJES`, `S-CIMENTACION`, `S-COLUMNAS`, `S-VIGAS`, `A-COTAS`, `C-NORTE`, `G-ROTULO` |
| `roof` | `A-EJES`, `S-CUBIERTA`, `S-VIGAS`, `A-PROYECCION`, `A-COTAS`, `A-NIVELES`, `C-NORTE`, `G-ROTULO` |
| `plumbing` | `A-EJES`, `A-MUROS`, `S-COLUMNAS`, `A-PUERTAS`, `A-VENTANAS`, `A-NIVELES`, `A-TEXTOS`, `C-NORTE`, `G-ROTULO`, `I-HIDRAULICA`, `I-SANITARIA` |
| `electrical` | `A-EJES`, `A-MUROS`, `S-COLUMNAS`, `A-PUERTAS`, `A-VENTANAS`, `A-NIVELES`, `A-TEXTOS`, `C-NORTE`, `G-ROTULO`, `I-ELECTRICA` |

## Helpers

- `archdraw.new_drawing()` returns an ezdxf R2018 document in metres (`units=6`, `$MEASUREMENT = 1`) with every `LAYERS` layer defined with its colour, lineweight, linetype and description.
- `archdraw.ensure_layers(doc)` adds the standard layers a document lacks and returns the names it added.
- `archdraw.mtext(msp, layer, lines, insert, height)` writes one `MTEXT`; `lines` may be a string or a sequence of strings joined with the DXF paragraph break `\P`.
- `archdraw.wall_rings(msp, axis_points, thickness, layer="A-MUROS", closed=False, openings=())` draws a wall around an axis path. `axis_points` is a list of `(x, y)` coordinates in metres, `thickness` is the total wall thickness, `openings` is a sequence of `(distance_along_axis, width)` rectangles to subtract, and `closed=True` closes the axis path. The helper writes every resulting exterior and interior ring as a closed `LWPOLYLINE` on `layer` and returns the entities.
- `archdraw.chain_dimensions(msp, points, offset, layer="A-COTAS", style="EZ_M_50_H25_CM")` writes aligned linear dimensions between consecutive `points`, offset by `offset` metres in the named ezdxf dimension style, and returns the dimension entities.

A minimal `cad.drawing` script that uses the helpers:

```python
import sys
from pathlib import Path

from facet_lib import archdraw

doc = archdraw.new_drawing()
msp = doc.modelspace()
archdraw.wall_rings(
    msp,
    [(0.0, 0.0), (5.0, 0.0), (5.0, 4.0), (0.0, 4.0)],
    0.15,
    closed=True,
    openings=[(2.0, 0.9)],
)
archdraw.mtext(msp, "A-TEXTOS", ["PLAN", "ESTUDIO"], (2.1, 1.8), 0.18)
archdraw.chain_dimensions(msp, [(0.0, 0.0), (2.5, 0.0), (5.0, 0.0)], -0.4)

out = Path(sys.argv[1])
doc.saveas(out.with_suffix(".dxf"))
```

The bundled example `packages/cad/examples/plan-layers.py` with `packages/cad/examples/plan-layers.toml` draws a small plan on `A-MUROS`, `A-PUERTAS`, `A-VENTANAS`, `A-COTAS` and `A-TEXTOS` and declares `units = "m"` plus `expect-layers` for those layers.

When a `cad.drawing` piece reads upstream files (such as a parcel DXF or auxiliary data), declare optional `dxf` (path) and/or `inputs` (list of paths, default `[]`):

- `dxf` is resolved relative to the piece directory, passed to the script as `sys.argv[2]` and `FACET_BASE_DXF`, and recorded in `provenance.inputs`.
- Each path in `inputs` is resolved relative to the piece directory, passed via `FACET_INPUTS` (`os.pathsep`-separated when non-empty), and recorded in `provenance.inputs` so `facet check` detects upstream changes. A declared `dxf` or `inputs` path that does not exist fails the run before the script starts.

## Plan sheets (`cad.sheets`)

`cad.sheets` turns one layered DXF (`dxf`) into `<name>.pdf` and `<name>-<n>.png` (150 dpi, one per sheet in order), with `kind = "document"` and `viewer = "document"`.

- Inputs: `dxf` (path), `name` (`^[a-z0-9][a-z0-9-]*$`), `project` (printed in every title block), optional `date` (printed in every title block; defaults to today in `YYYY-MM-DD` UTC), and `sheets` (at least one item).
- Each sheet takes either `state` (one of `archdraw.PLAN_STATES`) or `layers` (explicit list), `scale` (integer >= 1, denominator of `1:<scale>`), `paper` (`A4`–`A0`, default `A2`), `orientation` (`landscape` | `portrait`, default `landscape`), `title`, optional `code`, optional `window = [x0, y0, x1, y1]`, `dim-layers` (default `[]`, rendered in 50% grey), `color` (per-sheet `mono` | `grey` | `colour`, inherits the piece-level `color` when omitted), `fit` (default `false`), `north` (default `false`), and `scale-bar` (default `false`). The piece-level `color` (default `mono`) plots every layer black, `grey` plots greyscale, and `colour` keeps ACI colours; the receipt records each sheet's `color`, `north`, `scale_bar`, and `date`.
- Layers outside the sheet are switched off in the DXF before framing and rendering; entities on off layers are neither drawn nor counted in the bounding box.
- Framing centres the entity bounding box (or `window`) inside 10 mm margins and a 20 mm bottom title block strip (`project`, `title`, optional `code`, `paper`, `n/N`, `1:<scale>`, and `date` in DejaVu Sans). When `north = true`, a monochrome north arrow is drawn in the upper-right corner; when `scale-bar = true`, a calibrated 2-segment scale bar (25–60 mm on paper at the resolved scale) is drawn in the lower-left of the drawing area.
- Unknown `$INSUNITS` (outside `in`, `ft`, `mm`, `cm`, `m`) is refused as `invalid_input`. When content overflows at the asked scale and `fit` is `false`, the run is refused as `invalid_input`, naming the layer and entity handle extending the box the most, the paper size needed in mm, and the largest fitting scale in `1, 2, 5, 10, 20, 25, 50, 75, 100, 125, 150, 200, 250, 500, 750, 1000, 2000`. With `fit = true`, that largest fitting scale is used and both `scale_asked` and `scale_used` are recorded in the receipt.
- `verify` reopens `<name>.pdf` with `pypdf` (checking page count and each page's mm size within 0.5 mm) and checks each `<name>-<n>.png` pixel size at 150 dpi.

The bundled demo `packages/cad/examples/sheets-demo.toml` renders two sheets (`architectural` at 1:50 on A2 and `site` at 1:200 on A3 with `fit = true`) from `packages/cad/examples/plan-layers.dxf`.

## Extruded models (`cad.extrude`)

`cad.extrude` turns the closed wall polylines of a layered DXF into a metre model: `<name>.obj` (one `o` object, one `usemtl <layer>` per layer), `<name>.mtl`, `<name>.json` and a shaded `<name>.view.png` (1200 px wide), with `kind = "cad"` and `viewer = "cad"`.

- Inputs: `dxf` (path), `name` (`^[a-z0-9][a-z0-9-]*$`), `levels` (at least one `{ layer, z0, z1, window? }`) and `openings` (default `[]`, each `{ layer, sill, head }`). Heights, windows and openings are metres; `$INSUNITS` must be known (`in`, `ft`, `mm`, `cm`, or `m`).
- A level extrudes the closed polylines of `layer` between `z0` and `z1`; `window = [x0, y0, x1, y1]` keeps only polygons whose centroid lies inside (inclusive). The first matching window wins; an item without `window` is the fallback layer default, and unmatched polygons are counted in `warnings`. `z1` must exceed `z0`, `head` must exceed `sill`, and `window` must have `x1 > x0` and `y1 > y0`, otherwise the piece is refused as `invalid_input`.
- The layer region unions polylines that overlap without containment, then applies depth: even depth is solid, odd depth is a hole in its parent — so a partition inside a wall's inner ring is solid again. Open polylines, other entity types and degenerate rings are ignored and counted in `warnings`.
- Each opening is a hole through the walls it overlaps, built as three slabs (below `sill`, `sill`–`head` minus the opening, above `head`); an opening with no valid closed polylines or that overlaps no wall is ignored with a warning.
- `verify` re-reads `<name>.obj` and fails naming the layer when the mesh is not closed (an edge is not shared by two faces), has a degenerate face, or — for a layer without `openings`/`window` levels — differs from area × height by more than 0.1 %; it also checks `<name>.mtl` materials against the OBJ and `<name>.json` volume totals. `<name>.json` carries `units`, `total_volume_m3`, `bbox_m`, `bounds_m`, `warnings` and per-layer polygon count, area, volume and bounds.

The bundled demo `packages/cad/examples/extrude-demo.toml` extrudes the walls, door and window drawn by `packages/cad/examples/plan-layers.py`.

## Sculta parts (`sculta.model`)

`sculta.model` turns a Sculta-Pipe script (`script`, a `.pipe` file) into `<name>.step` (AP214 analytic B-rep, required), `<name>.glb`, `<name>.stl`, `<name>.obj` and `<name>.svg`, with `kind = "cad"` and `viewer = "cad"`. The pinned Sculta 0.4.7 engine (pure Rust, CPU only) evaluates the pipe once per artifact; every run lints first and refuses to ship lint errors or zero solids.

- Inputs: `script` (path), `name` (`^[a-z0-9][a-z0-9-]*$`), optional `expect-volume-mm3` / `volume-rel-tol` (default 0.001), `expect-bbox-mm` (one `{x, y, z}` item) / `bbox-abs-tol-mm` (default 0.01), `expect-solids` (default 1). Units are millimetres.
- `verify` re-runs lint plus the STEP scan and checks the AP214 marker with the expected solid count, volume and bounding box; the derived GLB, STL, OBJ and SVG must parse.
- `preview` renders the quad 4-view PNG and the dimensioned SVG blueprint in milliseconds.
- The engine resolves through `SCULTA_EXE`, then `PATH`; `facet pull sculta` installs the pinned per-platform binary, and `doctor` probes `sculta --version`.

The bundled demo `packages/sculta/examples/bracket.toml` exports the bracket plate drawn by `packages/sculta/examples/bracket.pipe`.

## Bob renders (`bob.render`, experimental)

`bob.render` turns a Sculta-Pipe script (`script`, a `.pipe` file) and a `name` into `<name>.png` (the path-traced still, one frame, required) and `<name>.gif` or `<name>.y4m` (the animation, required), with `kind = "cad"` and `viewer = "cad"`. It runs the pinned Bob 1.3 engine on the CPU, and it is experimental: Linux x86_64 only, with no installer beyond `facet pull bob`, which downloads the one pinned executable.

- Inputs: `script` (path), `name` (`^[a-z0-9][a-z0-9-]*$`), `frames` (1–240, default 24), `fps` (1–60, default 24), `format` (`gif` | `y4m`, default `gif`), `size` (`WxH`, at most 8192x4096; unset keeps the script's own `render(size=...)`).
- Numbers are in the script's units: `units("mm")`, `"cm"`, `"m"` or `"in"`; a script with no `units(...)` call is in metres. Other units are refused before the engine starts. The record and the preview report millimetres.
- The still is `bob eval --json --frames 1 [--size WxH] --render <out>/<name>.png <script>`; the animation is `bob eval --json --frames <N> --fps <fps> [--size WxH] --render <out>/<name>.<gif|y4m> <script>`. The engine answers one JSON line; a part that is not watertight refuses the run, naming the part.
- The language reference is `bob spec` on the pinned binary.
- `verify` re-checks the engine's geometry, the PNG (a fresh render of the same script gives the same bytes) and the animation's frame count (GIF graphic control blocks, or the Y4M frame size).
- `preview` shapes the still into the `cad` preview document.
- The engine is found only as the pinned download: `doctor` checks the platform, the model's SHA-256 and `bob 1.3` from `--version`, and at full depth one smoke render. A failed check names the fix `facet pull bob`.

The bundled demo `packages/bob/examples/spin.toml` renders a turning steel plate from `packages/bob/examples/spin.pipe`; `packages/bob/examples/plate.pipe` is the still.
