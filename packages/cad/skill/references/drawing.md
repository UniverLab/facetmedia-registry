# Drawing practice for fabrication-grade DXF

These rules decide whether a DXF survives outside facet: a CAD program, a
print shop, a cutting machine. `verify` now enforces header units and fails
on undefined layer, linetype and text-style references collected before the
audit, in addition to the audit and expected layers. The guidance below
keeps drawings unambiguous and fabrication-ready beyond those checks.

## Layers carry machine intent

Draw one shape on one layer, and name layers for what a machine should do
with them: cutting geometry on a cut layer, fold or bend lines on a layer
whose name says so, human labels on a text layer. Never leave a dimension
or annotation on the cut layer — a machine cannot tell it apart from the
part, and it will cut it into the piece. Architectural plans use their own
layer families (walls, openings, furniture, dimensions, labels); the rule
is the same either way: the layer says what happens to what is on it.

## Machine-read text is outlines, human text is TEXT

Font rendering inside cutting software is unreliable, so anything a
machine reads (engraving, marking) goes down as outline geometry or
polyline strokes on a marking layer, not as a `TEXT` entity. Keep DXF
`TEXT` for human labels only, and always set the alignment point equal to
the insertion point: a missing alignment point is invisible in ezdxf tests
and shows up only when another program lays the text out differently.

A line break inside an `MTEXT` entity is the two characters `\P` — `\n`
is not a break there and renders literally:

```python
label = msp.add_mtext("BATH\\PWC", dxfattribs={"layer": "labels"})
label.dxf.char_height = 0.15
label.set_location((1.0, 2.0))
```

## Profiles stay closed, entities stay unique

A cutting profile must be a closed loop — an open contour has no inside,
and it is the most common reason shops reject files. Close every cut
polyline, walk chained entities into loops, and report any gap with its
size and endpoints rather than silently bridging it. Delete duplicated
entities: two identical lines on top of each other cut twice and confuse
nesting.

## Frame the view in the file

Centre the model for whoever opens the DXF next (modelspace viewport set
to the drawing extents), even though facet renders its own PNG: downstream
programs open the file, not the preview.

## Match the entity set to the file version

Facet writes R2018, so lightweight polylines are the correct curve entity
and the older heavyweight form is wasteful. Never downgrade the file
version without changing the entity set to match, and never smuggle an
entity from a newer version into an older file.

## Architectural layer standard

`archdraw.LAYERS` fixes the layer names architectural plans share. Each value
is `(aci_color, lineweight_hundredths_mm, linetype, description)`; lineweight
is in hundredths of a millimetre, as DXF stores it.

| Layer | ACI | LW | Linetype | Description |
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

`archdraw.PLAN_STATES` names the layers on for each plan state; every other
layer is off. `site` shows the six `C-*` context layers plus `A-MUROS`,
`S-CUBIERTA`, `A-PROYECCION`, `L-VEGETACION` and `G-ROTULO`; `architectural`
adds the `A-*` set, `A-MUROS-BAJOS`, `A-PISOS`, `A-MOBILIARIO`, `A-COTAS` and
`L-VEGETACION`; `structural` shows `A-EJES`, the `S-*` structure layers,
`A-COTAS`, `C-NORTE` and `G-ROTULO`; `roof` shows `A-EJES`, `S-CUBIERTA`,
`S-VIGAS`, `A-PROYECCION`, `A-COTAS`, `A-NIVELES`, `C-NORTE` and `G-ROTULO`;
`plumbing` is the nine base layers plus `I-HIDRAULICA` and `I-SANITARIA`;
`electrical` is the nine base layers plus `I-ELECTRICA`.

Layers outside the standard are allowed; the standard keeps plans consistent
across sessions, it does not reject extra names.

```python
from facet_lib import archdraw

doc = archdraw.new_drawing()
msp = doc.modelspace()
archdraw.wall_rings(msp, [(0, 0), (5, 0), (5, 4), (0, 4)], 0.15, closed=True, openings=[(2.0, 0.9)])
archdraw.mtext(msp, "A-TEXTOS", ["PLAN", "ESTUDIO"], (2.1, 1.8), 0.18)
archdraw.chain_dimensions(msp, [(0, 0), (2.5, 0), (5, 0)], -0.4)
doc.saveas("plan.dxf")
```
