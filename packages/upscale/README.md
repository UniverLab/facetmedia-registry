# upscale

Deterministic 2x and 4x image super-resolution using the pinned
[Real-ESRGAN ncnn Vulkan](https://github.com/xinntao/Real-ESRGAN) Linux
release (`v0.2.5.0`, MIT / BSD-3-Clause, zero PyTorch) and Pillow. SPAN,
RealPLKSR and HAT models run through [Spandrel](https://github.com/chaiNNer-org/spandrel)
on CPU when torch and spandrel are installed. `facet run upscale.enhance`
upscales one PNG, JPEG, or WebP still to `<name>.<format>`.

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

## Verification, preview, and doctor

- `verify` re-opens each output with Pillow and checks exact
  `(src_width * scale, src_height * scale)` dimensions, valid format
  matching the suffix, and non-blank pixel extrema.
- `preview` writes `<asset>.preview.json` conforming to
  `schemas/preview/image.schema.json` with
  `prompt = "upscale <scale>x (<model>) of <image-stem>"` and `seed = 0`.
- `doctor`: `quick` checks the pinned zip byte size, extracted binary,
  `models/` directory, Pillow, and the active `path` check: `spandrel (torch X)`
  when the Spandrel backend is available, or `ncnn (spandrel unavailable: <reason>)`
  when it is not; `full` also upscales a synthetic 16x16 PNG to 64x64 in a
  temporary directory and reports clearly if Vulkan is unavailable.

## Bundled examples

- `upscale.enhance` — `examples/enhance.toml`: `facet example upscale.enhance --run`
