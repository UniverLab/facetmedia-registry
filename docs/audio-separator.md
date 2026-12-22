# audio-separator

User-facing notes for the `audio-separator` package (`facet = "audio"`,
`audio-separator.separate`, version `0.1.0`), which separates audio into 2, 4,
or 6 stems on CPU using `python-audio-separator` (`audio-separator[cpu]==0.49.1`)
with SHA-256 verified pinned models.

Requirements: CPU-only (`gpu = false`), `ram_gb = 8`, `disk_gb = 6`,
`exclusive = true`, Linux (`platforms = ["linux"]`).

## Inputs

`audio-separator.separate` accepts:

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `audio` | path | yes | — | Source audio or video file decoded with bundled `imageio-ffmpeg` |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Asset base name; writes `<name>-<stem>.<ext>` |
| `stems` | enum | no | `"2"` | `"2"` (`vocals`, `instrumental`), `"4"` (`drums`, `bass`, `other`, `vocals`), or `"6"` (`drums`, `bass`, `other`, `vocals`, `guitar`, `piano`) |
| `model` | enum | no | default for `stems` | `bs-roformer` (default for `"2"`), `mel-band-roformer` (`"2"`), `htdemucs` (default for `"4"`), or `htdemucs-6s` (default for `"6"`) |
| `output-format` | enum | no | `"wav"` | `"wav"` or `"flac"` |

`model` must match `stems`; pairing, for example, `stems = "4"` with
`bs-roformer` or `stems = "6"` with `htdemucs` fails validation.

Example piece fragment (`packages/audio-separator/examples/separate.toml`):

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

All 8 artifacts (checkpoint/weights and YAML config for each of the 4 models)
are pinned in `packages/audio-separator/package.toml` and
`packages/audio-separator/models.py` with exact byte sizes, SHA-256 digests, and
`MIT` license metadata (`commercial_use = true`, `requires_acceptance = false`):

- `bs-roformer` (2 stems, default): `bs-ckpt` (639,331,213 B), `bs-yaml` (2,273 B)
- `mel-band-roformer` (2 stems): `mel-ckpt` (1,007,816,988 B), `mel-yaml` (1,794 B)
- `htdemucs` (4 stems, default): `h4-yaml` (21 B), `h4-th` (84,141,911 B)
- `htdemucs-6s` (6 stems, default): `h6-yaml` (21 B), `h6-th` (54,996,327 B)

Before running `Separator`, `verify_model_files` validates byte size and SHA-256
for every required file without downloading anything. During separation,
`download_file_if_not_exists` is blocked on both the `Separator` instance and
class so missing, resized, tampered, or unpinned files always fail loudly with
`ModelVerificationError`. Run `facet pull audio-separator` to fetch the pinned
artifacts.

## Python API

`packages/audio-separator/models.py` exposes the direct separation helpers:

- `resolve_model(stems, model=None)` — validates `stems` (`2`, `4`, or `6`) and
  returns the matching `ModelSpec` (raising `ModelVerificationError` for
  unknown/unpinned models and `ValueError` for stem/model mismatches).
- `verify_model_files(spec, resolver, *, check_hash=True)` — checks exact byte
  size and SHA-256 for every file in `spec` without downloading.
- `stage_verified_model(spec, verified, stage_dir)` — links (or copies)
  verified files side by side under `stage_dir` for `Separator`.
- `separate_stems(audio_path, output_dir, output_name, model_paths, *, stems=2, model=None, options=None)` — verifies, stages, blocks downloads, separates,
  validates the exact stem count, and writes `<output_name>-<stem>.<ext>`.
  Accepts `SeparationOptions(output_format="wav", stage_root=None, separator_cls=None, check_hash=True)`.
- `all_model_ids()` — returns the 8 pinned model file IDs in declaration order.

## Outputs, verification, and previews

Each run emits `<name>-<stem>.<ext>` (`kind = "audio"`, `mime = "audio/wav"` or
`"audio/flac"`) with `license = "MIT"` (recorded in both `properties` and
`params`), `stem`, `stems`, `model`, `model_ids`, `duration_s`,
`sample_rate_hz`, `channels`, `lufs`, and `peak_dbfs`. For 2-stem models,
`(no vocals)` outputs are mapped to the `instrumental` stem label, and a
mismatched stem count or missing output file fails the run.

`verify` checks:

- Exact stem count matches the requested `stems` (`2`, `4`, or `6`).
- Each stem is readable, non-empty, and keeps duration within `0.25` s of the source.
- Peak level is at or below `0.0` dBFS.
- Integrated loudness is finite (and fails if every stem is silent while the source has signal).

`preview` writes `<asset>.preview.json` conforming to
`schemas/preview/audio.schema.json`. `doctor` checks model specs (including
per-file `MIT` license, positive byte sizes, and 64-hex SHA-256 pins), byte
sizes, SHA-256 hashes for all 8 pinned files, and runtime imports
(`audio_separator`, `torch`, `numpy`, `soundfile`, `pyloudnorm`,
`imageio_ffmpeg`) at `quick` depth, naming `facet pull audio-separator` as the
fix for any failure. At `full` depth it also separates a 1 s synthetic stereo
mix into 2 stems with `bs-roformer`.

## Bundled example

- `packages/audio-separator/examples/separate.toml` — separates the synthetic
  stereo fixture `examples/mix.wav` into 2 stems (`vocals`, `instrumental`) with
  `bs-roformer`. Copy with `facet example audio-separator.separate`.

## Licenses

`audio-separator`, Demucs v4, `pyloudnorm`, and all 8 pinned model artifacts
are `MIT` (`commercial_use = true`, `requires_acceptance = false`). Runtime
dependencies: PyTorch, `soundfile`, and `numpy` (`BSD-3-Clause`),
`imageio-ffmpeg` (`BSD-2-Clause`), and bundled FFmpeg (`GPL-3.0-or-later`).
