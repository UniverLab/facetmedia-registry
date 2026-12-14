# moss

User-facing notes for the `moss` package (`moss.sfx`), which generates 48 kHz mono WAV sound effects from an English description with MOSS-SoundEffect v2 and levels each effect to a target integrated loudness.

## Inputs

`moss.sfx` accepts:

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `description` | string | yes | — | English effect description; the pipeline appends the duration tag itself |
| `seconds` | number | yes | `(0, 30]` | Effect length in seconds; the pipeline denoises 30 s and trims |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Asset base name; writes `<name>.wav` |
| `target-lufs` | number | no | `-23.0` (`-30` to `-10`) | Levelling target in LUFS; `-23.0` suits beds under voice, higher targets suit hits |
| `steps` | integer | no | `100` (`1` to `200`) | Denoising steps (`num_inference_steps`) |
| `guidance` | number | no | `4.0` (`0` to `20`) | Guidance scale (`cfg_scale`) |
| `seed` | integer | no | `0` (`>= 0`) | Random seed for reproducible generation |

## Loudness levelling and `verify`

`run` requires `ffmpeg` on `PATH` and fails before any generation with `ffmpeg is not on PATH; install it with your package manager` if it is missing. A non-zero exit from `ffmpeg` in any pass ends the run with a `RuntimeError` carrying the last 400 characters of stderr.

During `run`, the runner levels the generated audio to `target-lufs` with `ffmpeg` at 48 kHz (`pcm_s16le`), applying in order: a double 60 Hz high-pass (`highpass=f=60,highpass=f=60`), gentle compression (`acompressor=threshold=-30dB:ratio=3:attack=5:release=120:makeup=1`), loudness normalisation (`loudnorm=I=<target-lufs>:TP=-1.5:LRA=11`), and a peak ceiling (`alimiter=limit=0.89:level=false`).

If the first pass is not within `0.1` LUFS of `target-lufs` (and both the generated audio and first pass are measurable), up to four trim passes apply `volume=<gain>dB,alimiter=limit=0.89:level=false` (where `<gain>` is `target-lufs` minus the previous measured LUFS) until a result lands within `0.1` LUFS, stopping early if a trim output is not measurable. If none lands within `0.1` LUFS, the runner keeps the measurable candidate closest to `target-lufs` (ties go to the earliest) and warns `cue leveled to <measured:.2f> LUFS, target <target:.2f>, after <n> trim passes`. If the generated audio or first pass is digital silence (non-measurable loudness), no trim pass runs, the first pass is returned, and the runner warns `cue loudness could not be measured (silence)`. Warnings appear in a top-level `warnings` list on the `run` result (next to `tool` and `assets`), omitted when empty.

The asset records `post: "levelled"`, `lufs_before` (measured before any stage), and `lufs_after` (measured on the returned cue); `lufs`, `lufs_before`, and `lufs_after` are JSON `null` when not measurable.

`verify` re-measures integrated loudness (`lufs`) and peak level (`peak_dbfs`) on `<name>.wav` and passes a cue if and only if:

- `abs(lufs - target-lufs) <= 1.0` (`lufs_tol = 1.0` LU, inclusive).

A cue outside that tolerance fails verification even if the limiter held its peak near the `-1.0 dBFS` cap (`lufs < target-lufs - 1.0` and `peak_dbfs >= -1.1`).

For every verified WAV, `metrics` records `lufs`, `target_lufs`, `peak_dbfs`, `duration_s`, and `peak_limited` (reported on both passing and failing cues). When a cue fails loudness verification, `metrics.reason` explains the mismatch with the measured LUFS, target, and tolerance — and appends `(peak-limited at cap)` when `peak_limited` is `true`, for example:

```text
-33.90 LUFS vs target -23.0 LUFS ±1.0 (peak-limited at cap)
```
