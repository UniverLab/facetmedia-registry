# upscale

Deterministic 2x and 4x image super-resolution using the pinned
[Real-ESRGAN ncnn Vulkan](https://github.com/xinntao/Real-ESRGAN) Linux
release (`v0.2.5.0`, MIT / BSD-3-Clause, zero PyTorch) and Pillow. SPAN,
RealPLKSR and HAT models run through [Spandrel](https://github.com/chaiNNer-org/spandrel)
on CPU when torch and spandrel are installed. `facet run upscale.enhance`
upscales one PNG, JPEG, or WebP still to `<name>.<format>`.
Single-step 2x video super-resolution runs through ComfyUI with the pinned
[RelayVSR X2](https://github.com/Comfy-Org/RelayVSR) INT8 weights
(Apache-2.0): `facet run upscale.video` upscales one MP4 clip to
`<name>.mp4` at twice the width and height.
The package needs a CUDA GPU because `facet run` starts ComfyUI for the
RelayVSR video model, even though the still upscale runs on the ncnn
binary; on a host without a GPU, doctor and run refuse it.

## Capabilities and pieces

`upscale.enhance` — 2x and 4x image super-resolution, image kind:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `image` | path | yes | — | PNG, JPEG, or WebP still, resolved relative to the piece |
| `name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; writes `<name>.<format>` |
| `scale` | enum | no | `4` | `2` or `4` |
| `model` | enum | no | `realesrgan-x4plus` | `realesrgan-x4plus`, `realesrgan-x4plus-anime`, `realesr-animevideov3` (ncnn), or `span-x4`, `realplksr-x4`, `hat-x4` (Spandrel, 4x-only) |
| `format` | enum | no | `png` | `png`, `jpg`, or `webp` |

Both `realesrgan-x4plus` and `realesrgan-x4plus-anime` are 4x-only models.
When `scale = "2"` is requested with either of those models, the runner
upscales 4x to a temporary PNG and downscales with Pillow
`Image.Resampling.LANCZOS` to exact `(width * 2, height * 2)`.
`realesr-animevideov3` runs natively at both `2` and `4`.

The Spandrel models are 4x-only and use the same 4x-then-Lanczos rule for
`scale = "2"`. They fail with the reason when torch or spandrel is missing;
they are never replaced by a Real-ESRGAN model. Each asset's
`params.backend` records `ncnn` or `spandrel`.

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

- `verify` re-opens each output with Pillow and checks exact
  `(src_width * scale, src_height * scale)` dimensions, valid format
  matching the suffix, and non-blank pixel extrema.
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
- `doctor`: `quick` checks the pinned zip byte size, extracted binary,
  `models/` directory, Pillow, and the active `path` check: `spandrel (torch X)`
  when the Spandrel backend is available, or `ncnn (spandrel unavailable: <reason>)`
  when it is not, plus the RelayVSR weights, the Apache-2.0 license record,
  the ComfyUI checkout, and the single-step flow; `full` also upscales a
  synthetic 16x16 PNG to 64x64 in a temporary directory and reports clearly
  if Vulkan is unavailable.

## Bundled examples

- `upscale.enhance` — `examples/enhance.toml`: `facet example upscale.enhance --run`
- `upscale.video` — `examples/video.toml`: `facet example upscale.video --run`
