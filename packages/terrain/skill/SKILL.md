---
name: terrain
description: Topographic contour lines, terrain mesh and parcel boundaries in metres on the architectural layer standard from Copernicus DEM and coordinates.
---
# Terrain

Generate site topography (`terrain.contours`) from Copernicus DEM GLO-30
elevation tiles and parcel boundaries (`terrain.parcel`) from coordinates,
KML or GeoJSON. Both capabilities project WGS 84 coordinates with `pyproj` to
the local UTM zone and shift them to `(0, 0)` in metres on the architectural
layer standard (`archdraw`), so they overlay cleanly in the same DXF drawing.
CPU only, no disk tile cache.

## When to use

- Starting a site plan from real terrain elevations (`terrain.contours`):
  writes `<name>.dxf` (contours on `C-TOPO-MAESTRAS` and `C-TOPO-CURVAS`,
  elevation labels on `C-TOPO-COTAS`), `<name>.obj` (relative terrain mesh
  with outward normals), and `<name>.json` (site metrics, warnings, and
  Copernicus attribution).
- Drafting a property boundary (`terrain.parcel`): reads `points`, `kml` or
  `geojson`, writes one closed `LWPOLYLINE` and side-length labels on `C-LOTE`
  in `<name>.dxf`, and `<name>.json` (area in m², perimeter, side lengths,
  origin, and UTM zone).
- Co-locating parcel and contours: run `terrain.contours` first, then pass
  the resulting `<name>.dxf` as `dxf` and set `origin = { lat = ..., lon = ... }`
  equal to the contours' `lat` and `lon` in `terrain.parcel` so both share the
  exact `(0, 0)` origin and UTM zone.

## Pieces

Topography around a site centre (`examples/contours-demo.toml`):

```toml
capability = "terrain.contours"

[inputs]
lat = 6.2442
lon = -75.5812
radius-m = 120
interval-m = 1
index-every = 5
scale = 1000
name = "contours-demo"
```

Parcel boundary from coordinates (`examples/parcel-demo.toml`), or co-located
with `contours-demo` by adding `dxf = "contours-demo.dxf"` and
`origin = { lat = 6.2442, lon = -75.5812 }`:

```toml
capability = "terrain.parcel"

[inputs]
name = "parcel-demo"
points = [
  { lat = 6.2440, lon = -75.5815 },
  { lat = 6.2440, lon = -75.5810 },
  { lat = 6.2445, lon = -75.5810 },
  { lat = 6.2445, lon = -75.5815 },
]
```

## Judging the result

- `verify` audits the DXF (0 errors, 0 fixes, `$INSUNITS = 6` metres), checks
  `C-TOPO-CURVAS`, `C-TOPO-MAESTRAS`, and `C-TOPO-COTAS` (for `contours`) or
  `C-LOTE` (for `parcel`), verifies every contour elevation is a multiple of
  `interval-m`, verifies the `.obj` vertex count matches the grid, and checks
  that `<name>.json` agrees with the geometry files.
- Always check `warnings` in `<name>.json` and the asset receipt:
  - Copernicus DEM GLO-30 is a surface model with 30 m cells and an absolute
    vertical accuracy below 4 m at 90% confidence — it is approximate and a
    project going to construction needs a topographic survey.
  - When site relief inside `radius-m` is below `min-relief-m` (default `5` m),
    a nearly-flat warning reports the relief, radius, and mean slope.
- Cite Copernicus on the first sheet (on `G-ROTULO` or `A-TEXTOS`) together
  with the approximation disclaimer:
  `produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved.`

## Pitfalls

- Never omit `origin` when combining a parcel with contours: without `origin`,
  `terrain.parcel` centres `(0, 0)` on the parcel centroid instead of the
  contours' `(lat, lon)`.
- Provide exactly one of `points`, `kml`, or `geojson` for `terrain.parcel`;
  supplying zero or more than one fails validation.
- Heights are metres above the EGM2008 geoid in the DXF and JSON
  (`height_centre_m` is the raw DEM centre elevation); `<name>.obj` shifts Z
  relative to the working-grid datum (`obj_datum_m`) so the mesh has `z = 0`
  at `(0, 0)`.
- `scale >= 500` raises `C-TOPO-CURVAS` lineweight from `13` to `18` (0.18 mm)
  and sets label height to `2 mm * scale / 1000` metres so contours stay legible
  when plotted.
