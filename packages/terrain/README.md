# terrain

Topographic contour lines and terrain mesh from Copernicus DEM GLO-30 elevation
data (`terrain.contours`), and parcel boundaries from coordinates, KML or
GeoJSON (`terrain.parcel`), both projected to UTM in metres on the same local
origin `(0, 0)` and written to the architectural layer standard (`archdraw`).

CPU only (`ram_gb = 2`, `disk_gb = 1`, `gpu = false`).

## Capabilities

- `terrain.contours`: reads only the window covering `(lat, lon)` ± `radius-m`
  (plus a 1-cell margin) from the public `copernicus-dem-30m` S3 bucket via
  anonymous HTTPS range requests, smooths with a 3×3 numpy box filter when
  `smooth = true`, extracts contours with `contourpy`, writes `<name>.dxf`,
  `<name>.obj` and `<name>.json`, and emits approximation and nearly-flat
  warnings plus the Copernicus attribution.
- `terrain.parcel`: projects a parcel outer ring from `points`, `kml` or
  `geojson` to UTM shifted to `origin` (default: parcel centroid), writes a
  closed `LWPOLYLINE` and side lengths on `C-LOTE` in `<name>.dxf` and area,
  perimeter, side lengths, origin and UTM zone in `<name>.json`.

## Bundled examples

`facet example <capability> --run` copies the capability's example, with
every file it names, into a fresh folder and runs it there:

- `terrain.contours` — `examples/contours-demo.toml`: `facet example terrain.contours --run`
- `terrain.parcel` — `examples/parcel-demo.toml`: `facet example terrain.parcel --run`

`terrain.contours` needs internet access to the public Copernicus DEM bucket;
`terrain.parcel` runs offline.
