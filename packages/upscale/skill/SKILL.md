---
name: upscale
description: 2x/4x image super-resolution (SeedVR2 3B int8 via ComfyUI, Spandrel) and single-step 2x video super-resolution (RelayVSR X2 via ComfyUI).
---
# upscale

`upscale.enhance` turns a low-resolution PNG, JPEG, or WebP still into a
sharper 2x or 4x image with SeedVR2 3B int8 diffusion restoration through
the pinned ComfyUI checkout. The output keeps the source proportion and
its long side never exceeds 3072 pixels: when `scale` times the source
would pass it, the factor is reduced so the long side lands exactly on
3072. The Spandrel models (`span-x4`, `realplksr-x4`, `hat-x4`) run through
torch on CPU when torch and spandrel are installed (`uv` in this package).

## When to use

- When an existing PNG, JPEG, or WebP still is too small for print,
  slides, or video frames and needs clean 2x or 4x super-resolution.
- When you want diffusion restoration on a GPU (NVIDIA, or AMD under
  WSL2): `seedvr2` (the default) runs SeedVR2 3B int8 through ComfyUI.
- Use `span-x4`, `realplksr-x4` or `hat-x4` when torch and spandrel are
  installed and the matching weights are pulled. They are 4x models; a 2x
  request runs 4x and downscales with Lanczos. On an AMD card only
  `seedvr2` is available.
- When the target would exceed 3072 on the long side, expect the run to
  print a `scale reduced by the 3072 limit` line and to record
  `scale_requested`, `scale_applied` and `scale_capped` in the asset.
- Use `upscale.video` for single-step 2x video super-resolution with
  RelayVSR X2 (INT8) via ComfyUI: one MP4 clip in, one MP4 at twice the
  width and height out. `steps` and `cfg` are fixed at 1; anything else
  fails instead of running multi-step diffusion.

## Pieces

```toml
capability = "upscale.enhance"

[inputs]
image = "fixture.png"
name = "fixture-4x"
scale = "4"
model = "seedvr2"
format = "png"
```

- `image` (path, required): local PNG, JPEG, or WebP still resolved
  relative to the piece file.
- `name` (string, required, `^[a-z0-9][a-z0-9-]*$`): output asset base
  name; writes `<name>.<format>`.
- `scale` (`"2"` or `"4"`, default `"4"`): target scale factor.
- `model` (`"seedvr2"`, `"span-x4"`, `"realplksr-x4"`, or `"hat-x4"`,
  default `"seedvr2"`). `seedvr2` runs SeedVR2 3B int8 through ComfyUI;
  the last three run through Spandrel and fail with the reason when torch or
  spandrel is missing. A Spandrel model is never replaced by `seedvr2`.
  On an AMD card only `seedvr2` is available.
- `format` (`"png"`, `"jpg"`, or `"webp"`, default `"png"`).

Note: the output keeps the source proportion with its long side capped at
3072 pixels. The source is resized with Pillow Lanczos
(`Image.Resampling.LANCZOS`) to the exact target, reflection-padded to a
multiple of 64, restored at that size with no further resize, and cropped
back to the exact target.

```toml
capability = "upscale.video"

[inputs]
video = "clip.mp4"
name = "clip-2x"
seed = 0
detail = 1.0
```

- `video` (path, required): local MP4 clip resolved relative to the
  piece file.
- `name` (string, required, `^[a-z0-9][a-z0-9-]*$`): output asset base
  name; writes `<name>.mp4`.
- `seed` (integer, default `0`): sampling seed.
- `detail` (number, default `1.0`, `0` to `1`): detail strength of the
  single-step upscale. There are no `steps` or `cfg` inputs: the flow
  runs `KSampler` at `steps = 1`, `cfg = 1`, `denoise = 1`.

## Judging the result

`verify` checks that every output opens cleanly in Pillow, matches the
expected format, has non-blank pixel extrema, and has the exact target
dimensions (`src * scale`, or the 3072-capped size when the cap reduced
the factor). `preview` writes `schemas/preview/image.schema.json`
metadata with `prompt = "upscale <scale>x (<model>) of <stem>"` and
`seed = 0`.

`upscale.video` `verify` probes each output MP4 with FFmpeg and checks
exact 2x width and height, the source frame count, the source frame rate
within 0.01 fps, and a decodable container. `preview` writes
`schemas/preview/video.schema.json` metadata with
`prompt = "upscale video 2x (relayvsr-x2) of <stem>"`. Each video asset's
`params.backend` records `relayvsr` and its `license` record is RelayVSR
`Apache-2.0`.

`facet doctor upscale` checks the GPU, the SeedVR2 and RelayVSR models
with their declared byte counts, the Apache-2.0 license records, the
ComfyUI checkout, and Pillow at `quick` depth, and probes the ComfyUI
server at `full` depth. Each output's `params.backend` records `seedvr2`,
`spandrel`, or `relayvsr`.

## Pitfalls

- **GPU required.** `facet run` starts ComfyUI for the SeedVR2 still
  model and the RelayVSR video model; the package needs an NVIDIA GPU
  (8 GB VRAM) or an AMD card, and on a host without a GPU, doctor and
  run refuse it.
- **3072 cap.** The long side of an enhance output never exceeds 3072
  pixels; a 4x upscale of anything larger than 768 on the long side is
  reduced, and the run says so on stderr and in the asset params.
- **AMD runs seedvr2 only.** On an AMD card `span-x4`, `realplksr-x4`
  and `hat-x4` are rejected before the server starts.
- **JPEG drops alpha.** Choosing `format = "jpg"` flattens/converts
  alpha channels to RGB; use `png` or `webp` to preserve transparency.
- **4x-only models at 2x.** Expect a brief 4x intermediate pass when
  combining `scale = "2"` with a Spandrel model.
- **Spandrel needs torch.** `span-x4`, `realplksr-x4` and `hat-x4` fail
  without torch and spandrel; `seedvr2` keeps working without them.
- **Video runs on ComfyUI, one step only.** `upscale.video` starts the
  pinned ComfyUI checkout like the `comfy-xl` package and runs
  `flows/relayvsr-x2.json` at `steps = 1`, `cfg = 1`. Asking for any
  other step or guidance count fails instead of quietly running
  multi-step diffusion.

Sources and licences are listed in `skill/references/sources.md`.
