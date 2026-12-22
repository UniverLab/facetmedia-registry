# audio-separator

User-facing notes for the `audio-separator` package (`audio-separator.separate`), which separates audio into 2, 4, or 6 stems on CPU using `python-audio-separator` with SHA-256 verified pinned models.

## Inputs

`audio-separator.separate` accepts:

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `audio` | path | yes | — | Source audio or video file decoded with bundled `imageio-ffmpeg` |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Asset base name; writes `<name>-<stem>.<ext>` |
| `stems` | enum | no | `"2"` | `"2"` (vocals, instrumental), `"4"` (drums, bass, other, vocals), or `"6"` (drums, bass, other, vocals, guitar, piano) |
| `model` | enum | no | default for `stems` | `bs-roformer`, `mel-band-roformer`, `htdemucs`, or `htdemucs-6s` |
| `output-format` | enum | no | `"wav"` | `"wav"` or `"flac"` |

Example piece fragment:

```toml
capability = "audio-separator.separate"

[inputs]
audio = "mix.wav"
name = "mix-stems"
stems = "2"
model = "bs-roformer"
output-format = "wav"
```

## Pinned models and no silent downloads

All 8 artifacts (checkpoint/weights and YAML config for each of the 4 models) are pinned in `packages/audio-separator/package.toml` and `packages/audio-separator/models.py` with exact byte sizes, SHA-256 digests, and `MIT` license metadata:

- `bs-roformer` (2 stems): `bs-ckpt`, `bs-yaml`
- `mel-band-roformer` (2 stems): `mel-ckpt`, `mel-yaml`
- `htdemucs` (4 stems): `h4-yaml`, `h4-th`
- `htdemucs-6s` (6 stems): `h6-yaml`, `h6-th`

Before running `Separator`, `verify_model_files` validates byte size and SHA-256 for every required file without downloading anything. During separation, `download_file_if_not_exists` is blocked so missing or unpinned files always fail loudly.

## Outputs, verification, and previews

Each run emits `<name>-<stem>.<ext>` (`kind = "audio"`, `mime = "audio/wav"` or `"audio/flac"`) with `license = "MIT"`, `stem`, `stems`, `model`, `model_ids`, `duration_s`, `sample_rate_hz`, `channels`, `lufs`, and `peak_dbfs`.

`verify` checks:

- Exact stem count matches the requested `stems` (`2`, `4`, or `6`).
- Each stem is readable, non-empty, and keeps duration within `0.25` s of the source.
- Peak level is at or below `0.0` dBFS.
- Integrated loudness is finite (and fails if every stem is silent while the source has signal).

`preview` writes `<asset>.preview.json` conforming to `schemas/preview/audio.schema.json`. `doctor` checks model specs, byte sizes, SHA-256 hashes, and imports at `quick` depth, and separates a 1 s synthetic stereo mix at `full` depth.
