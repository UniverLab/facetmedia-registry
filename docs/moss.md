# moss

User-facing notes for the `moss` package (`moss.sfx`), which generates 48 kHz mono WAV sound effects from an English description with MOSS-SoundEffect v2 and normalises each effect to a target integrated loudness.

## Inputs

`moss.sfx` accepts:

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `description` | string | yes | — | English effect description; the pipeline appends the duration tag itself |
| `seconds` | number | yes | `(0, 30]` | Effect length in seconds; the pipeline denoises 30 s and trims |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Asset base name; writes `<name>.wav` |
| `target-lufs` | number | no | `-23.0` (`-30` to `-10`) | Normalisation target in LUFS; `-23.0` suits beds under voice, higher targets suit hits |
| `steps` | integer | no | `100` (`1` to `200`) | Denoising steps (`num_inference_steps`) |
| `guidance` | number | no | `4.0` (`0` to `20`) | Guidance scale (`cfg_scale`) |
| `seed` | integer | no | `0` (`>= 0`) | Random seed for reproducible generation |

## Loudness normalisation and `verify`

During `run`, the runner levels the generated audio to `target-lufs` with `ffmpeg`: a double 60 Hz high-pass, gentle compression, loudness normalisation to the target, and a `0.89` peak ceiling at 48 kHz, then up to four trim passes to land within 0.1 LUFS. A cue whose loudness cannot be measured (digital silence) warns `cue loudness could not be measured (silence)`; a cue the ceiling holds below the target warns `cue leveled to <measured> LUFS, target <target>, after <n> trim passes`. The asset records `post: "levelled"` with `lufs_before` and `lufs_after` (`null` when not finite).

`verify` re-measures integrated loudness (`lufs`) and peak level (`peak_dbfs`) on `<name>.wav` and passes a cue if and only if:

- `abs(lufs - target-lufs) <= 1.0` (`lufs_tol = 1.0` LU, inclusive).

A cue outside that tolerance fails verification even if the normaliser held its peak at the `-1.0 dBFS` cap (`lufs < target-lufs - 1.0` and `peak_dbfs >= -1.1`).

For every verified WAV, `metrics` records `lufs`, `target_lufs`, `peak_dbfs`, `duration_s`, and `peak_limited` (reported on both passing and failing cues). When a cue fails loudness verification, `metrics.reason` explains the mismatch with the measured LUFS, target, and tolerance — and appends `(peak-limited at cap)` when `peak_limited` is `true`, for example:

```text
-33.90 LUFS vs target -23.0 LUFS ±1.0 (peak-limited at cap)
```
