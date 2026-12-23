---
name: lavasr
description: Restore vocals and upsample 8-48 kHz speech to 48 kHz with optional denoise on CPU via LavaSR v2, with verified receipt and Apache-2.0 / MIT license record.
---
# lavasr

`lavasr.restore` restores a voice clip — or the audio track of a video — by
upsampling 8–48 kHz audio to 48 kHz with optional neural denoising on CPU via
LavaSR v2. It writes `<name>.wav` (`audio`) and `<name>.receipt.json`
(`text`), preserving source channel count and duration. This package is
CPU-only (`gpu = false`): there is no GPU path.

## When to use

- **Degraded recordings or low-rate TTS outputs** sound muffled, narrowband,
  or telephone-quality (8–24 kHz) and need bandwidth restoration up to 48 kHz.
- Choose **`lavasr.restore` vs `deepfilter.enhance`**:
  - Use `lavasr.restore` when you need **bandwidth super-resolution** (8 to
    48 kHz) plus optional denoising, or when you must preserve stereo channels.
  - Use `deepfilter.enhance` when the take is already a **48 kHz recording**
    and you want dedicated mono neural noise suppression without bandwidth
    synthesis.
- **Does not normalise loudness**: chain `lavasr.restore` →
  `ffmpeg.normalize` when a delivery loudness target applies.

## Pieces

Restore the lab's synthetic 8 kHz fixture (`examples/restore.toml`):

```toml
capability = "lavasr.restore"

[inputs]
audio = "voice-low.wav"
name = "voice-restored"
```

Required inputs: `audio` (local audio or video decodable by bundled FFmpeg)
and `name` (`[a-z0-9][a-z0-9-]*`, writing `<name>.wav` and
`<name>.receipt.json`). Optional inputs: `input-sr` (integer `8000`–`48000`,
defaults to the decoded source rate clamped to that range), `denoise`
(boolean, default `true`), and `batch` (boolean, default `false`, processing
in 1.28 s batches trimmed back to source duration).

## Judging the result

The run emits `<name>.wav` at 48 kHz with `duration_s`, `sample_rate_hz`,
`channels`, `lufs`, and `peak_dbfs`, plus `<name>.receipt.json` recording
`device = "cpu"`, `src_ch`, `src_sr`, `src_dur`, `sr = 48000`, `denoise`,
`stages` (`decode`, optional `denoise`, `enhance_48k`), and `licenses`
(`["Apache-2.0", "MIT"]`).

`verify` passes only when:

- The WAV parses at `48000` Hz with the exact source channel count.
- Duration is non-zero and stays within `0.15` s of the source duration.
- Peak is at or below `0.0` dBFS and integrated loudness is finite (not
  silent when the source has signal).
- `<name>.receipt.json` is present and records `device = "cpu"`, `sr = 48000`,
  the matching `denoise` flag and stages, and both `Apache-2.0` and `MIT`
  licenses. Missing or incomplete receipts fail verification.

`preview` writes an `audio` preview for `<name>.wav` and a `generic` preview
for `<name>.receipt.json`. `doctor` checks the pinned checkout, model files,
and imports at `quick` depth, and restores a 1 s synthetic 8 kHz sine at
`full` depth.

## Pitfalls

- **CPU-only constraint**: `lavasr.restore` always runs on CPU (`gpu = false`);
  there is no CUDA/MPS flag and no GPU acceleration path.
- **No missing receipt**: deleting or omitting `<name>.receipt.json` makes
  `verify` fail even when `<name>.wav` is valid.
- **Set `input-sr` when audio was already upsampled**: if a 16 kHz voice was
  saved inside a 48 kHz container, set `input-sr = 16000` so the crossover
  (`input_sr // 2`) matches the real bandwidth instead of 24 kHz.
- **Licence duality**: the upstream LavaSR repository `LICENSE` is
  `Apache-2.0` while its `pyproject.toml` classifier declares `MIT`; both are
  recorded in the manifest and in every run receipt.
- Full guidance with sources: `references/sources.md`.
