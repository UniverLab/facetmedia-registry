# terrain

User-facing notes for the `terrain` package: how `terrain.contours` turns Copernicus DEM GLO-30 elevation data around a site centre into contour lines and a terrain mesh, and how `terrain.parcel` turns coordinates, KML or GeoJSON into a parcel boundary. Both project coordinates with `pyproj` to the UTM zone of the centre (or a caller-chosen projected `epsg` such as `9377`, or for `terrain.parcel` a projected EPSG declared in a GeoJSON `crs` member) and shift them so the centre (or the chosen `origin`) is `(0, 0)` in metres on the architectural layer standard, so a parcel and its contours overlay in the same DXF drawing.

## `terrain.contours`

Reads anonymous HTTPS range requests from the public `copernicus-dem-30m` S3 bucket — only the window covering `(lat, lon)` ± `radius-m` plus a one-cell margin, from up to four 1°×1° tiles when the circle crosses a tile edge (30 s timeout per request, three attempts with backoff; a failed tile is `download_failed` naming the tile address and HTTP status). Nothing is cached on disk beyond the run's outputs.

Inputs:

| Input | Type | Bounds / values | Default when omitted |
| --- | --- | --- | --- |
| `lat`, `lon` | number | site centre in decimal degrees (WGS 84) | — (required) |
| `radius-m` | number | 30 to 1500 | `120` |
| `interval-m` | number | ≥ 0.25 | `1` |
| `index-every` | integer | ≥ 2 | `5` |
| `scale` | integer | sheet scale denominator, e.g. 1000 for 1:1000 | `1000` |
| `label-intermediates` | boolean | label every contour, not only masters | `false` |
| `smooth` | boolean | 3×3 numpy box filter on the height grid for contours/mesh | `true` |
| `min-relief-m` | number | relief below which a nearly-flat warning fires | `5` |
| `resample-m` | number | optional cell size in metres (`0.5`–`30`) for bilinear resampling | — |
| `epsg` | integer | projected EPSG code (`1024`–`32767`), e.g. `9377` | auto UTM zone |
| `dxf` | path | existing DXF to add the contour layers to | a new `archdraw` drawing |
| `name` | string | `^[a-z0-9][a-z0-9-]*$` | — (required) |

Outputs: `<name>.dxf`, `<name>.obj` and `<name>.json`.

- Contours come from `contourpy` at multiples of `interval-m`. Every `index-every`-th contour goes on `C-TOPO-MAESTRAS`, the rest on `C-TOPO-CURVAS`; elevation texts sit on `C-TOPO-COTAS` at `2 mm * scale / 1000` metres high, on master contours only unless `label-intermediates` is set. At `scale` 500 or more the intermediate contours' lineweight rises from 13 to 18 hundredths of a millimetre so they stay legible on the printed sheet. When `smooth` is `true` (the default), a 3×3 box filter is applied to the elevation grid for contours and the mesh; when `resample-m` (`0.5`–`30` m) is set, that working grid is bilinearly resampled onto a regular grid at that cell spacing before contour extraction and mesh export.
- `<name>.obj` is a mesh with one vertex per working-grid cell inside the circle's bounding square, heights relative to the working grid's interpolated centre height (`obj_datum_m`, so `z = 0` at `(0, 0)`), two triangles per cell, outward normals.
- `<name>.json` and asset properties record the centre, CRS (`crs`, such as `EPSG:32618` or `EPSG:9377`), UTM zone label (`utm_zone`, `<zone>N`/`<zone>S` for auto UTM or `EPSG:<code>` when `epsg` is set) and offset, the tile names and access date, radius, interval, `resample_m` (`null` when `resample-m` is omitted), `grid_shape` (of the working grid used for contours and mesh), `obj_datum_m` (working-grid centre height subtracted from `<name>.obj`), plus the height at the centre (`height_centre_m`), min/max height, relief, mean and maximum slope in percent (all computed from the raw unsmoothed DEM grid), the `attribution` text and the warnings; an unknown or non-projected `epsg` fails with `ValueError`.
- Warnings, always in the receipt and the json: the data is a 30 m-cell surface model with absolute vertical accuracy below 4 m at 90% confidence — approximate, and a project going to construction needs a topographic survey; and, when the raw DEM relief inside `radius-m` is below `min-relief-m`, a nearly-flat warning giving the relief, the radius and the mean slope.
- Cite the data on the first sheet (on `G-ROTULO` or `A-TEXTOS`) with the attribution text from the json: `produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved.`

`verify` runs the DXF audit (0 errors, 0 fixes), checks that `C-TOPO-CURVAS`, `C-TOPO-MAESTRAS` and `C-TOPO-COTAS` exist, that every contour's height is a multiple of `interval-m`, that the mesh vertex count matches the grid and that the json agrees with the files.

## `terrain.parcel`

Exactly one of `points` (an array of at least three `{lat, lon}` items), `kml` or `geojson` defines the boundary; a KML or GeoJSON file contributes its first polygon's outer ring. GeoJSON files declaring a top-level named `crs` member (for example `urn:ogc:def:crs:EPSG::9377`) are reprojected to WGS 84 with `pyproj` (a malformed or unrecognized `crs` fails with `ValueError` naming the file). When the declared `crs` is a projected CRS with an EPSG code and no explicit `epsg` is passed, that declared code becomes the output projection; an explicit `epsg` always takes precedence. All coordinates — from `points`, `kml`, `geojson` without a `crs` member, and `origin` — must be finite WGS 84 degrees (`-90`..`90` lat, `-180`..`180` lon); out-of-range coordinates such as projected metres without a GeoJSON `crs` member fail with `ValueError` instead of being treated as degrees.

| Input | Type | Bounds / values | Default when omitted |
| --- | --- | --- | --- |
| `points` / `kml` / `geojson` | array / path | exactly one source | — (one required) |
| `origin` | object `{lat, lon}` | shifted to `(0, 0)` in metres | the parcel's centroid |
| `epsg` | integer | projected EPSG code (`1024`–`32767`), e.g. `9377` | GeoJSON declared projected CRS, else auto UTM zone |
| `dxf` | path | existing DXF to add the boundary to | a new `archdraw` drawing |
| `name` | string | `^[a-z0-9][a-z0-9-]*$` | — (required) |

The boundary is written as one closed `LWPOLYLINE` on `C-LOTE` with the length of each side as a text at its midpoint on `C-LOTE`; `<name>.json` and asset properties hold the area in square metres, the perimeter, each side's length, the origin, the CRS (`crs`) and the UTM zone label (`utm_zone`, `<zone>N`/`<zone>S` for auto UTM or `EPSG:<code>` when `epsg` is passed or the GeoJSON declares a projected CRS with an EPSG code; an unknown or non-projected `epsg` fails with `ValueError`).

To place the parcel on the same drawing as the contours, pass the contours' `<name>.dxf` as `dxf`, set `origin` equal to the contours' `lat` and `lon`, and ensure both use the same `epsg` (for example, passing the GeoJSON's declared projected EPSG to `terrain.contours` or overriding `epsg` on `terrain.parcel`) — without `origin` the parcel centres on its own centroid and without matching `epsg` the projections differ, so the two drawings will not line up.

`verify` audits the DXF and checks the `C-LOTE` layer and the json agreement as for `contours`.

## Examples

`packages/terrain/examples/contours-demo.toml` draws contours around a site in Colombia; `packages/terrain/examples/parcel-demo.toml` draws a parcel from four points and can be co-located with it via `dxf` and `origin`. `terrain.contours` needs internet access to the Copernicus bucket; `terrain.parcel` runs offline.
