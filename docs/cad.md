# cad

User-facing notes for the `cad` package: how a `cad.drawing` script uses `facet_lib.archdraw`, the architectural layer standard and the drawing helpers for plans in metres.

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

The bundled example `packages/cad/examples/plan-layers.py` with `packages/cad/examples/plan-layers.toml` draws a small plan on `A-MUROS`, `A-COTAS` and `A-TEXTOS` and declares `units = "m"` plus `expect-layers` for those layers.
