# rembg

Background removal from photos with rembg on CPU:
`facet run rembg.cutout` turns a photo into an alpha PNG and, beside it,
a checkerboard `-checkerboard` PNG so a person can judge thin edges. CPU only,
no GPU flag; the default `u2netp` ONNX weights file arrives through
`facet pull rembg` and is checked by sha256 in `doctor`, while the
bigger `birefnet-general` weights for the `birefnet` edge mode are pulled
the same way and checked by size only when that mode runs. The
`birefnet-hr` ONNX weights (`birefnet-hr/model.onnx`) for native 2048×2048
matting and the BEN3 `ben3.onnx` weights for the `ben3` edge mode and
`rembg.video` arrive through the same pull and are checked by size and
sha256 when requested.

## Capabilities and pieces

`rembg.cutout` — background removal, image kind:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `photo` | path | yes | — | PNG, JPEG or WebP, resolved relative to the piece |
| `edge-mode` | string | no | `plain` | `plain`, `decontaminate` (coloured halo), `matting`, `birefnet`, `birefnet-hr` (native 2048×2048 matting) or `ben3` (hair and fur); alternatives, not layers |

`run` writes two assets into the output directory: `<photo-stem>.png`,
the RGBA cutout, and `<photo-stem>-checkerboard.png`, the cutout pasted over a
white-and-grey checkerboard (32 px tiles, the lab's `plate-checkerboard.png`
recipe). Both records carry the photo's stem as their name, seed 0 — the
cutout is deterministic given the weights, so the seed only labels the
record — and `properties` with the measured `width`/`height` (the
checkerboard adds `"checkerboard": true`). With `edge-mode = "birefnet-hr"`
the cutout runs the BiRefNet-HR ONNX path natively at 2048×2048 with ImageNet
normalisation and no silent resize (other input sizes fail), recording the
MIT license entry on the asset. With `edge-mode = "ben3"` the
cutout runs the BEN3 ONNX fast path instead of rembg: a 1024 px square RGB
input whose mask becomes the alpha channel, so hair and transparency survive
as graded semi-transparent pixels.

`rembg.video` — background removal from a clip, video kind:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `video` | path | yes | — | MP4 or WebM, resolved relative to the piece |

`run` shells out to the host `ffmpeg` to extract each frame as a PNG, cuts
every frame through BEN3, and encodes the alpha frames into one transparent
`<video-stem>.webm` (libvpx-vp9, `yuva420p`). The record carries the video's
stem as its name, seed 0, `kind` `video`, `mime` `video/webm`, and
`properties` with the frame count. Intermediate frame PNGs are removed after
a successful encode, so only the `.webm` stays beside them.

## Clean paper

`rembg.paper` returns a plate to clean flat paper, so stains and torn
corners disappear: the object's silhouette keeps its original pixels while
everything outside becomes even paper.

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `plate` | path | yes | — | PNG, JPEG or WebP, resolved relative to the piece |

`run` writes exactly one asset, `<plate-stem>-paper.png` (RGB). The mask
comes from the same `u2netp` session with `only_mask=True`, thresholded at
40, widened with `MaxFilter(15)` and softened with `GaussianBlur(6)`. The
paper colour is the median of the border: the first and last 30 rows, 300 px
in from each side. Outside the silhouette the plate blends into that colour
plus generated grain (sigma 1.6, `default_rng(7)`); inside it, the original
RGB is kept untouched. `verify` therefore expects an RGB PNG for `paper`
(the cutout and its `-checkerboard` sibling keep their RGBA/RGB modes).

Use it for plates photographed on parchment that go to the web, where a
convincingly flat background matters more than a transparent one. This is a
port of the lab's `tools/papel_limpio.py`; `lamina_web.py` stays out — it is
a univerlab.org pipeline, not part of this package.

## Verification and preview

`verify` re-opens each PNG with Pillow: it must be a readable PNG at the
run's size, RGBA for the cutout and RGB for the `-checkerboard` file (the
piece's `photo` names both exactly; the `-checkerboard` suffix is the fallback
when no `photo` is in the request). `preview` writes the image kind's
fields for each asset — `prompt` is `cutout of <photo-stem>`, `seed` 0,
`width`/`height` measured from the PNG — matching
`schemas/preview/image.schema.json`.

In `ben3` mode `verify` additionally demands alpha fidelity, not just a mask:
more than 0.5 % of pixels must be semi-transparent (graded hair edges) and
all four corners fully transparent, so a flat two-tone mask fails. In
`birefnet-hr` mode `verify` runs those same alpha fidelity checks and also
requires native 2048×2048 resolution (`native_resolution: true`), rejecting
downscaled proxies. `verify`
on `rembg.video` checks the `.webm` exists, carries the video suffix, and is
not empty; `preview` writes the video kind's fields with the same prompt and
the frame size measured through `ffprobe`.

A person judges the result on the checkerboard asset: semi-transparent fringes,
halo pixels and missed wisps show against the checkerboard while the
alpha PNG stays untouched for compositing. `facet doctor rembg` runs two
checks, both quick, plus extras when a mode needs them:

- `imports`: rembg, onnxruntime and Pillow import, with versions.
- `weights`: `u2netp.onnx` exists at its manifest size and hashes to the
  manifest's sha256.
- `birefnet-weights`: `birefnet-general` exists at its manifest size
  (the manifest pins its sha256 as well; the check only measures size);
  only in `birefnet` edge mode.
- `birefnet-hr-weights`: `birefnet-hr/model.onnx` exists at its manifest
  size and hashes to the manifest's sha256; only in `birefnet-hr` edge mode.
- `ben3-weights`: `ben3.onnx` exists at its manifest size and hashes to the
  manifest's sha256; only in `ben3` edge mode and for `rembg.video`.
- `ffmpeg`: the host `ffmpeg` binary the video path shells out to;
  only for `rembg.video`.

Every failing check names `facet pull rembg` as its fix.

## Lab measurements

Measured with `examples/remove.py`
(`new_session("u2netp", providers=["CPUExecutionProvider"])`): on the
a 1344×768 test photo (`photo.png`, not shipped) rembg 2.0.67's U2NetP cutout took 1.48 s on
CPU, 66.59 % of pixels transparent, and the checkerboard view kept the figure,
the book and the lamp — the three subjects the photo was shot for. The
package pins rembg 2.0.87, the first release with the `decontaminate`
option the `decontaminate` edge mode passes; the session call and the
weights are unchanged.

## Licences

rembg's code is MIT (Daniel Gatis). The U2NetP weights are U-2-Net,
Apache-2.0 (xuebinqin et al.), fetched from rembg's pinned release URL;
the manifest records the sha256, size, licence and terms URL. The BEN3
weights are MIT (PramaLLC), the BiRefNet weights are MIT
(ZhengPeng7 et al.), and the BiRefNet-HR ONNX matting weights
(`PinkPixel/birefnet-hr-matting-onnx`) are MIT, all recorded the same way. The rest of
the chain: onnxruntime (MIT), Pillow (MIT-CMU), NumPy (BSD-3-Clause),
plus rembg's own dependencies (pymatting MIT, scikit-image BSD-3-Clause,
scipy BSD-3-Clause, pooch BSD-3-Clause, tqdm MIT, jsonschema MIT).

## Bundled examples

`facet example <capability> --run` copies the capability's example, with
every file it names, into a fresh folder and runs it there:

- `rembg.cutout` — `examples/cutout.toml`: `facet example rembg.cutout --run`
- `rembg.paper` — `examples/paper.toml`: `facet example rembg.paper --run`
- `rembg.video` — `examples/video.toml` (tiny four-frame `clip.mp4`): `facet example rembg.video --run`

The first run pulls the U2NetP weights; CPU only.
