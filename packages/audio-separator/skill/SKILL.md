---
name: audio-separator
description: Separate audio into 2, 4, or 6 stems on CPU using python-audio-separator with BS-RoFormer, Mel-Band RoFormer, and Demucs v4 pinned by SHA-256.
---
# audio-separator

`audio-separator.separate` splits an audio or video file into 2, 4, or 6 stems
on CPU with `python-audio-separator` (`audio-separator[cpu]==0.49.1`), emitting
`<name>-<stem>.<ext>` audio assets with `license = "MIT"`. All 8 model files
are pinned by exact byte size and SHA-256, and silent downloads are blocked.

## When to use

- Isolate **vocals and instrumental** (2 stems) using `bs-roformer` (default)
  or `mel-band-roformer` before denoising (`deepfilter.enhance`) or speech
  transcription (`whisper.transcribe`).
- Split a music mix into **4 stems** (`drums`, `bass`, `other`, `vocals`) with
  `htdemucs`, or **6 stems** (adding `guitar` and `piano`) with `htdemucs-6s`.
- Require **reproducible, offline-verified weights**: every file must pass byte
  size and SHA-256 verification before `Separator` loads it; unpinned models
  and network downloads are refused.

## Pieces

Separate the bundled synthetic stereo fixture into 2 stems
(`examples/separate.toml`):

```toml
capability = "audio-separator.separate"

[inputs]
audio = "mix.wav"
name = "mix-stems"
stems = "2"
model = "bs-roformer"
output-format = "wav"
```

Required inputs: `audio` (local audio or video decodable by bundled FFmpeg)
and `name` (`[a-z0-9][a-z0-9-]*`, writing `<name>-<stem>.<ext>`). Optional
inputs: `stems` (`"2"`, `"4"`, `"6"`, default `"2"`), `model` (`bs-roformer`,
`mel-band-roformer`, `htdemucs`, `htdemucs-6s`; defaults to `bs-roformer` for
`2`, `htdemucs` for `4`, and `htdemucs-6s` for `6`), and `output-format`
(`wav` or `flac`, default `wav`).

## Judging the result

Each emitted asset carries `duration_s`, `sample_rate_hz`, `channels`, `lufs`,
`peak_dbfs`, `stem`, `stems`, `model`, `model_ids`, and `license = "MIT"`.

`verify` passes when:

- The asset count equals the requested stem count (`2`, `4`, or `6`).
- Each stem is readable, non-empty, and stays within `0.25` s of the source
  duration.
- Each stem peak is at or below `0.0` dBFS.
- Integrated loudness is finite (and fails if every stem is silent while the
  source has signal).

`preview` writes an `audio` preview (`<asset>.preview.json`) matching
`schemas/preview/audio.schema.json`. `doctor` checks all model specs, byte
sizes, SHA-256 hashes, and imports at `quick` depth, and separates a 1 s
synthetic stereo mix at `full` depth.

## Pitfalls

- **No silent downloads**: missing, resized, or tampered weights fail
  verification immediately; run `facet pull audio-separator` to fetch pinned
  files.
- **Model and stem count must match**: pairing `stems = "4"` with
  `bs-roformer` or `stems = "6"` with `htdemucs` fails validation.
- **CPU-only and exclusive**: `gpu = false`, `ram_gb = 8`, `disk_gb = 6`,
  `exclusive = true` on Linux; avoid running heavy jobs concurrently.
- **Individual stems can be quiet**: a 6-stem mix without guitar or piano may
  legitimately emit a quiet stem; `verify` fails only non-finite loudness or
  when every stem is silent on a non-silent source.
- **MIT license record**: `audio-separator`, Demucs v4, `pyloudnorm`, and all
  pinned model artifacts are MIT.
- Full guidance with sources: `references/sources.md`.
