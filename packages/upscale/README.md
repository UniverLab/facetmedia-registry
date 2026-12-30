# upscale

2x and 4x image super-resolution with [SeedVR2](https://github.com/Comfy-Org/SeedVR2)
3B int8 diffusion restoration through the pinned ComfyUI checkout
(Apache-2.0). The output keeps the source proportion and its long side
never exceeds 3072 pixels. SPAN, RealPLKSR and HAT models run through
[Spandrel](https://github.com/chaiNNer-org/spandrel) on CPU when torch and
spandrel are installed. `facet run upscale.enhance` upscales one PNG,
JPEG, or WebP still to `<name>.<format>`.
Single-step 2x video super-resolution runs through ComfyUI with the pinned
[RelayVSR X2](https://github.com/Comfy-Org/RelayVSR) INT8 weights
(Apache-2.0): `facet run upscale.video` upscales one MP4 clip to
`<name>.mp4` at twice the width and height.
The package needs a GPU (NVIDIA, or AMD under WSL2) because `facet run`
starts ComfyUI for the SeedVR2 still model and the RelayVSR video model;
on a host without a GPU, doctor and run refuse it.

## Capabilities and pieces

`upscale.enhance` — 2x and 4x image super-resolution, image kind:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `image` | path | yes | — | PNG, JPEG, or WebP still, resolved relative to the piece |
| `name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; writes `<name>.<format>` |
| `scale` | enum | no | `4` | `2` or `4` |
| `model` | enum | no | `seedvr2` | `seedvr2` (SeedVR2 3B int8 via ComfyUI), or `span-x4`, `realplksr-x4`, `hat-x4` (Spandrel, 4x-only) |
| `format` | enum | no | `png` | `png`, `jpg`, or `webp` |

The output keeps the source proportion with its long side capped at 3072
pixels: when `scale` times the source would pass it, the factor is reduced
so the long side is exactly 3072. The source is resized with Pillow
`Image.Resampling.LANCZOS` to the exact target, reflection-padded to a
multiple of 64, restored at that size with no further resize, and cropped
back. When the cap reduced the factor, the run prints
`scale reduced by the 3072 limit: requested <n>x, applied <f>x` on stderr
and the asset params record `scale_requested`, `scale_applied` and
`scale_capped: true` (otherwise the three fields repeat the scale with
`scale_capped: false`).

The Spandrel models are 4x-only and use a 4x-then-Lanczos rule for
`scale = "2"`. They fail with the reason when torch or spandrel is missing;
they are never replaced by `seedvr2`, and on an AMD card they are rejected
before the server starts. Each asset's `params.backend` records `seedvr2`
or `spandrel`.

`upscale.video` — single-step 2x video super-resolution, video kind:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `video` | path | yes | — | MP4 clip decodable by FFmpeg, resolved relative to the piece |
| `name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; writes `<name>.mp4` |
| `seed` | integer | no | `0` | Sampling seed |
| `detail` | number | no | `1.0` | Detail strength, `0` to `1` |

The flow runs `KSampler` at `steps = 1`, `cfg = 1`, `denoise = 1` with the
`euler` sampler and `simple` scheduler. Each asset's `params.backend`
records `relayvsr` and its `license` record is RelayVSR `Apache-2.0`.

## Verification, preview, and doctor

- `verify` re-opens each output with Pillow and checks the exact target
  dimensions (`src * scale`, or the 3072-capped size when the cap reduced
  the factor), valid format matching the suffix, and non-blank pixel extrema.
- `preview` writes `<asset>.preview.json` conforming to
  `schemas/preview/image.schema.json` with
  `prompt = "upscale <scale>x (<model>) of <image-stem>"` and `seed = 0`.
- `upscale.video` `verify` probes each output MP4 with FFmpeg and checks
  exact `(src_width * 2, src_height * 2)` dimensions, the source frame
  count, the source frame rate within 0.01 fps, and a decodable container.
  `preview` writes `<asset>.preview.json` conforming to
  `schemas/preview/video.schema.json` with
  `prompt = "upscale video 2x (relayvsr-x2) of <video-stem>"`.
  Single-step is enforced: `steps != 1` or `cfg != 1` in the inputs or the
  flow fails with `ValueError` instead of running multi-step diffusion.
- `doctor`: `quick` checks the GPU, the SeedVR2 and RelayVSR models with
  their declared byte counts, the Apache-2.0 license records, the ComfyUI
  checkout, and Pillow; `full` also probes the ComfyUI server facet starts.

## Bundled examples

- `upscale.enhance` — `examples/enhance.toml`: `facet example upscale.enhance --run`
- `upscale.video` — `examples/video.toml`: `facet example upscale.video --run`
