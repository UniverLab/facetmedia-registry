---
name: rembg
description: Cut a photo's background out or return a plate to clean paper on CPU with rembg's U2NetP, writing an alpha PNG or an even-paper RGB PNG.
---
# rembg

`rembg.cutout` removes a photo's background with rembg's U2NetP running on
`CPUExecutionProvider`: it writes `<photo-stem>.png` with an alpha channel
and `<photo-stem>-checkerboard.png`, the same cutout over a checkerboard so a
person can judge thin edges without touching the alpha file.

`rembg.paper` returns a plate to clean flat paper: the object's silhouette
keeps its original pixels while everything outside it becomes even paper
with grain, so stains and torn corners go away. It writes exactly one
asset, `<plate-stem>-paper.png` (RGB).

`rembg.video` cuts a video's background out through the BEN3 ONNX fast path:
each frame gets a graded alpha mask and the frames are packed into one
transparent `<video-stem>.webm` (libvpx-vp9, `yuva420p`).

## When to use

- When a piece needs a subject cut out of its photo — a product shot, a
  portrait, an object on a plain backdrop — as an alpha PNG.
- When edge quality matters: the `-checkerboard` asset exists so a person can
  review hair, fur and thin outlines before the cutout ships.
- When the work must stay on CPU: U2NetP is the small model, about 4.6 MB
  of weights and a couple of seconds per photo.

## Pieces

```toml
[inputs]
photo = "photo.png"
```

`photo` is the photo, resolved relative to the piece file. `run` writes
`<photo-stem>.png` (RGBA) and `<photo-stem>-checkerboard.png` (the cutout over a
white-and-grey checkerboard) into the output directory.

For clean paper, give the plate instead:

```toml
[inputs]
plate = "plate.png"
```

`plate` is the plate, resolved the same way relative to the piece file.
`run` writes `<plate-stem>-paper.png` (RGB) only.

For video, give the clip instead:

```toml
[inputs]
video = "clip.mp4"
```

`video` is the clip, resolved the same way relative to the piece file.
`run` shells out to the host `ffmpeg` to extract each frame as a PNG, cuts
every frame out through BEN3, and encodes the alpha frames into
`<video-stem>.webm` (transparent, libvpx-vp9 with `yuva420p`) only. A
missing `ffmpeg` fails `doctor` with the install fix.

This is a port of the paper-cleaning tool; `lamina_web.py` stays
out — it is a univerlab.org pipeline, not part of this package.

## Edges and limits

The cutout runs one rembg pass and takes an optional `edge-mode`. Try the
modes in this order; each costs more than the one before:

1. **`plain`** (the default) runs U2NetP alone: a couple of seconds per photo
   on CPU. Start here.
2. **`decontaminate`** (`edge-mode = "decontaminate"`, rembg's `-dc`) removes
   backdrop colour left in the fringe. Use it when a subject shot on a
   strongly coloured backdrop keeps a coloured halo. It is still seconds.
3. **`matting`** (`edge-mode = "matting"`, rembg's `-a`) runs alpha matting
   through pymatting for hair, fur and wispy edges. It takes minutes rather
   than seconds and needs noticeably more RAM; use it when plain or
   decontaminate softens or eats fine detail.
4. **`birefnet`** swaps the session for the `birefnet-general` model: the
   slowest, highest-quality option for hair and fur. Its ~972 MB weights are
   fetched once on first use, and a run then costs more time and memory than
   U2NetP.
5. **`birefnet-hr`** (`edge-mode = "birefnet-hr"`) runs the BiRefNet-HR ONNX
   matting path natively at 2048×2048 on CPU for fine-edge preservation, with
   no silent resize: inputs that are not exactly 2048×2048 fail. Its ~932 MB
   weights are MIT-licensed and fetched by `facet pull rembg`.
6. **`ben3`** (`edge-mode = "ben3"`) runs the BEN3 ONNX fast path instead of
   rembg: the 167M-parameter model writes a graded alpha straight from its
   mask, so hair and transparency survive without the minutes that `matting`
   costs. It is the fast option for fine detail; `birefnet` stays the
   slowest, highest-quality rembg-session one.

The modes are alternatives, not layers: `matting` already decontaminates, so
there is no matting-plus-decontaminate combination. A halo that survives
`matting` is better handled by `birefnet` than by stacking modes.
`birefnet-hr` and `ben3` skip rembg entirely and run ONNX directly; `ben3`
is also the mode `rembg.video` uses for every frame.

- **Large plates.** U2NetP on a photo past roughly 4096 px on the long side
  risks the memory blow-up: downscale before the piece and keep the cutout at
  the size you need. `birefnet` is heavier still.

A flat, solid AI backdrop is better cut with a chroma key than with a matte:
when the backdrop is one known colour, key it out and skip rembg entirely.
`rembg.paper` shares the same mask and the same limits: a halo left by the
cutout is paper-coloured in the cleaned plate too.

## Judging the result

`verify` re-opens both PNGs: the cutout must be RGBA, the checkerboard RGB, and
both must be readable PNGs at the photo's size. `preview` writes the image
kind's fields for each asset with the prompt `cutout of <photo-stem>` and
seed 0 — the cutout is deterministic given the weights, so the seed only
labels the record. A person judges the edges on the checkerboard asset: a halo,
a eaten edge or a leftover background patch is caught by eye. In `ben3`
mode `verify` additionally demands alpha fidelity, not just a mask: more
than 0.5 % of pixels must be semi-transparent (graded hair edges) and all
four corners must be fully transparent, so a flat mask fails. In
`birefnet-hr` mode `verify` checks those same alpha fidelity rules plus
native 2048×2048 resolution (`native_resolution: true`), rejecting a
downscaled proxy. `verify` on
`rembg.video` checks the `.webm` exists, carries the video suffix, and is
not empty; `preview` writes the video kind's fields with the same prompt.

A 1344×768 test photo (`photo.png`, not shipped) cut out in 1.48 s on CPU with rembg
2.0.67's U2NetP and left 66.59 % of pixels transparent; the checkerboard view
kept the figure, the book and the lamp. The package ships that lab run:
`examples/remove.py` (the script), `examples/measurement.json` (its record),
`examples/plate-checkerboard.png` (the checkerboard) and `examples/README.md`.

## Pitfalls

- **Judge the checkerboard, not the alpha.** Transparent pixels are invisible on
  a light page; the checkerboard makes semi-transparent and missed edges
  visible. The alpha PNG itself is never composited for review.
- **U2NetP is the small model.** Fine hair and wispy edges benefit from a
  bigger session model; `rembg.cutout` defaults to `u2netp` for CPU speed and
  takes `edge-mode = "birefnet"` for the bigger model.
- **The weights come from `facet pull rembg`.** A missing or mismatched
  `u2netp.onnx` fails `doctor` with that fix; tests and CI never download.
  `rembg.paper` uses the same `u2netp` session and the same pull. The
  `birefnet` edge mode also needs the pinned `birefnet-general` file, which
  `facet pull rembg` fetches (~972 MB). The `birefnet-hr` edge mode needs
  the pinned `birefnet-hr/model.onnx` (~932 MB), checked for size and sha256
  only in `birefnet-hr` mode. The `ben3` edge mode and
  `rembg.video` need the pinned `ben3.onnx` instead, fetched by the same
  pull; `doctor` checks its size and sha256 only when `ben3` is requested.
- **Record the numbers.** Read the alpha channel after a run: the four corner
  values and the share of fully transparent pixels are the cheapest sanity
  record, and they catch an inverted or empty mask that a thumbnail hides.
- **Attribution.** rembg's code is MIT (Daniel Gatis); the U2NetP weights
  are U-2-Net, Apache-2.0 (xuebinqin et al.), fetched by
  `facet pull rembg`; all are recorded in the manifest. The BEN3 weights
  are MIT (PramaLLC), the BiRefNet weights are MIT (ZhengPeng7 et al.),
  the BiRefNet-HR ONNX matting weights (`PinkPixel/birefnet-hr-matting-onnx`)
  are MIT, and all are recorded the same way.

Sources for these rules, with their licences, are in
`skill/references/sources.md`.
