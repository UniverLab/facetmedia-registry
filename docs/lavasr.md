# lavasr

User-facing notes for the `lavasr` package (`lavasr.restore`), which restores vocals and upsamples narrowband or degraded recordings (8–48 kHz) to 48 kHz with optional denoising on CPU via LavaSR v2.

## Inputs

`lavasr.restore` accepts:

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `audio` | path | yes | — | Source audio or video file decoded with bundled `imageio-ffmpeg` preserving source channels |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Asset base name; writes `<name>.wav` and `<name>.receipt.json` |
| `input-sr` | integer | no | `8000`–`48000` | Assumed effective bandwidth sample rate; defaults to the source rate clamped to `8000`–`48000` |
| `denoise` | boolean | no | `true` | Run LavaSR v2's denoiser stage before 48 kHz bandwidth extension |
| `batch` | boolean | no | `false` | Process audio in 1.28 s batches; trimmed back to the source duration |

Example piece fragment:

```toml
capability = "lavasr.restore"

[inputs]
audio = "voice-low.wav"
name = "voice-restored"
```

## Outputs and receipt

Every run executes on CPU and emits two assets:

- `<name>.wav` (`kind = "audio"`, `mime = "audio/wav"`): restored 48 kHz 16-bit PCM WAV preserving source channel count and duration.
- `<name>.receipt.json` (`kind = "text"`, `mime = "application/json"`): pipeline receipt recording `device` (`"cpu"`), `src_ch`, `src_sr`, `src_dur`, `sr` (`48000`), `input_sr`, `denoise`, `batch`, `stages` (`["decode", "denoise", "enhance_48k"]` when `denoise = true`, or `["decode", "enhance_48k"]` when `denoise = false`), `licenses` (`["Apache-2.0", "MIT"]`), `model_id` (`"lavasr-v2"`), and `source_rev`.

## Verification and previews

`verify` checks that `<name>.wav` is readable at 48000 Hz, preserves the source channel count, keeps duration within `0.15` s of the source, has peak at or below `0.0` dBFS, and has finite integrated loudness (failing silent outputs when the source has signal). It also requires `<name>.receipt.json` to exist and record `device = "cpu"`, `sr = 48000`, the matching `denoise` flag and stages, and both `Apache-2.0` and `MIT` licenses. A missing or incomplete receipt fails verification.

`preview` writes an `audio` preview (`<name>.wav.preview.json`) for the WAV and a `generic` preview (`<name>.receipt.json.preview.json`) for the receipt.

## CPU-only constraint and pairing with `deepfilter`

`lavasr.restore` runs strictly on CPU (`gpu = false`) with no GPU execution path. Use `lavasr.restore` when a voice clip needs bandwidth extension from narrowband (8–24 kHz) to 48 kHz—such as degraded recordings or low-rate TTS outputs—with optional denoising; use `deepfilter.enhance` when you already have a 48 kHz voice take and want dedicated neural noise suppression. Follow restoration with `ffmpeg.normalize` when a loudness target applies.
