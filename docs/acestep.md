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
| `seed` | integer | no | `0` | Random seed; a bed is reproducible from its seed; on interior silence the run retries with `seed` + 1 (three retries) and records `seeds_tried` |
| `steps` | integer | no | the tier's | Denoising steps; a set value wins over the tier default |
| `guidance` | number | no | the tier's | Guidance scale, sent as the flow `cfg`; a set value wins over the tier default |
| `bpm` | number | no | `30` to `300` | Tempo hint; unset keeps the flow default |
| `key` | string | no | — | Musical key hint; unset keeps the flow default |
| `time-signature` | string | no | `2/4`, `3/4`, `4/4`, `6/8` | Metre hint; unset keeps the flow default |
| `tier` | string | no | `2b` (default), `xl` | Tier; `2b` is turbo at 8 steps and cfg 1, `xl` is the 4B DiT at 12 steps and cfg 7 and needs >=12 GB VRAM |

## Tiers

`acestep.bed` renders on the `2b` tier (ACE-Step 1.5 turbo) unless the piece sets `tier = "xl"`. The `xl` tier runs the 4B DiT for higher music fidelity and needs at least 12 GB of free VRAM; the 8 GB lab machine cannot run it. `doctor` refuses an `xl` piece below that bar with `XL needs >=12 GB VRAM` and the `2b` fallback. The tiers map to the flow's steps and cfg: `2b` runs 8 steps at cfg 1, `xl` runs 12 steps at cfg 7; an explicit `steps` or `guidance` value wins over the tier default. Both tiers verify the same way: duration within 1 s, peak above -40 dBFS and no interior silence.

## Structure, retry and peak

Every piece renders the fixed six-part lyrics (`[Intro]`, `[Verse]`, `[Chorus]`, `[Bridge]`, `[Chorus]`, `[Outro]`) through ComfyUI's own ACE-Step 1.5 nodes (turbo UNet, the two Qwen clips as `type = "ace"`, the 1.5 VAE, 8 euler steps on the `simple` scheduler at cfg 1); the caption goes in the flow tags.

After generation the runner measures the audio with `ffmpeg` `silencedetect` at -45 dB with a 2 s minimum. A silence ending at the end of the file is trailing and ignored; any other silence is interior, and interior seconds are reported under `interior_silence_s`. On interior silence the runner regenerates with `seed` + 1, then + 2, then + 3, and keeps the first attempt without interior silence; the record carries every seed tried in `seeds_tried` and the kept one in `seed`. If all four attempts have interior silence, the last audio is kept, the run warns `every attempt had interior silence (seeds [...])`, and verification fails it with `interior_silence_s`, so the run exits 3.

The audio is normalised so its peak lands on -1 dBFS: gain is applied only when the peak sits above -1 dBFS, and quieter audio is never amplified, so no sample clips. Without `ffmpeg` on `PATH` the retry is skipped and a single attempt is kept.

## Beds longer than 30 s (`target-duration`)

`target-duration` (seconds, above 30 and up to 300) builds a bed longer than 30 s from one 30 s render, by chaining its musical body with 1 s crossfades and a 1.2 s fade out.

- `duration` must then be `30`, because the render is fixed at 30 s; any other value is refused before anything runs, as is any `target-duration` outside `(30, 300]`, with a message giving the range.
- `run` and `verify` need `ffmpeg` on `PATH` when `target-duration` is set, and fail with `ffmpeg is not on PATH; install it with your package manager` if it is missing. The build checks before requesting any render. Without `target-duration`, `run` measures interior silence and retries only when `ffmpeg` is present, and `verify` skips the silence check without it.
- The build makes one 30 s render and cuts its musical body at silence: a silence is 0.5 s or more below -50 dB, and dips shorter than 0.5 s are kept as music. The body starts where a silence starting at 0 ends (or at 0) and ends 0.2 s before the next silence (or at the end of the render). A render with too little music is refused with `render has too little music`, naming where its first silence starts.
- The body copies are joined with 1 s crossfades, trimmed to the target, passed through a limiter and closed with a 1.2 s fade out. The bed keeps the render's sample rate and channel count, is 16-bit PCM WAV, has its peak set to -1 dBFS (quieter audio untouched), and lasts the target within 1.0 s.
- Before delivery the build runs the silence check below on the finished bed. If a silence of 0.5 s or more starts before the target minus 1.2 s, the run fails with the silence position and the target and advises running again with a different `seed`; no `<name>.wav` is left, and the render file is removed in every case.
- `verify` checks the duration against `target-duration` instead of `duration` and additionally fails a bed with a silence starting before the target minus 1.2 s, reporting the position and the target under `metrics.reason`.
- Known limit: the body is cut only at silence, so a decaying ACE-Step outro that stays above -50 dB can repeat mid-bed.
