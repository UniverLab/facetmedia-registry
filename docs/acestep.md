# acestep

User-facing notes for the `acestep` package (`acestep.bed`), which composes instrumental beds from an English caption with ACE-Step 1.5, reproducible from a seed.

## Inputs

`acestep.bed` accepts:

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `caption` | string | yes | — | English style caption; the runner refuses one asking for voice |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Asset base name; writes `<name>.wav` |
| `duration` | number | yes | at most `30` | Seconds of music; must be `30` when `target-duration` is set |
| `target-duration` | number | no | above `30`, up to `300` | Builds a bed longer than 30 s from one 30 s render (see below) |
| `seed` | integer | no | `0` | Random seed; a bed is reproducible from its seed |
| `steps` | integer | no | `8` | Denoising steps (`inference_steps`) |
| `guidance` | number | no | `7.0` | Guidance scale (`guidance_scale`) |
| `bpm` | number | no | `30` to `300` | Tempo hint |
| `key` | string | no | — | Musical key hint |
| `time-signature` | string | no | `2/4`, `3/4`, `4/4`, `6/8` | Metre hint |
| `tier` | string | no | `2b` (default), `xl` | Model tier; `xl` is the 4B DiT and needs >=12 GB VRAM with offload |

## Tiers

`acestep.bed` renders on the `2b` tier (ACE-Step 1.5 turbo) unless the piece sets `tier = "xl"`. The `xl` tier runs the 4B DiT for higher music fidelity and needs at least 12 GB of free VRAM with offload; the 8 GB lab machine cannot run it. `doctor` refuses an `xl` piece below that bar with `XL needs >=12 GB VRAM with offload; use tier 2b fallback`. Both tiers verify the same way: duration within 1 s and peak above -40 dBFS.

## Beds longer than 30 s (`target-duration`)

`target-duration` (seconds, above 30 and up to 300) builds a bed longer than 30 s from one 30 s render, by chaining its musical body with 1 s crossfades and a 1.2 s fade out.

- `duration` must then be `30`, because the render is fixed at 30 s; any other value is refused before anything runs, as is any `target-duration` outside `(30, 300]`, with a message giving the range.
- `run` and `verify` need `ffmpeg` on `PATH` when `target-duration` is set, and fail with `ffmpeg is not on PATH; install it with your package manager` if it is missing. The build checks before requesting any render. Without `target-duration` the behaviour is unchanged and `ffmpeg` is not needed.
- The build makes one 30 s render and cuts its musical body at silence: a silence is 0.5 s or more below -50 dB, and dips shorter than 0.5 s are kept as music. The body starts where a silence starting at 0 ends (or at 0) and ends 0.2 s before the next silence (or at the end of the render). A render with too little music is refused with `render has too little music`, naming where its first silence starts.
- The body copies are joined with 1 s crossfades, trimmed to the target, passed through a limiter and closed with a 1.2 s fade out. The bed keeps the render's sample rate and channel count, is 16-bit PCM WAV, is normalised to -16 LUFS, and lasts the target within 1.0 s.
- Before delivery the build runs the silence check below on the finished bed. If a silence of 0.5 s or more starts before the target minus 1.2 s, the run fails with the silence position and the target and advises running again with a different `seed`; no `<name>.wav` is left, and the render file is removed in every case.
- `verify` checks the duration against `target-duration` instead of `duration` and additionally fails a bed with a silence starting before the target minus 1.2 s, reporting the position and the target under `metrics.reason`.
- Known limit: the body is cut only at silence, so a decaying ACE-Step outro that stays above -50 dB can repeat mid-bed.
