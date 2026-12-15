# moss — MOSS-SoundEffect v2

Described sound effects with
[OpenMOSS/MOSS-SoundEffect-v2.0](https://huggingface.co/OpenMOSS-Team/MOSS-SoundEffect-v2.0)
(**Apache-2.0**). One capability, `moss.sfx`, writing 48 kHz mono WAVs.

## The code comes from a pinned source checkout

The pipeline code is `moss_soundeffect_v2` inside the MOSS-TTS source
checkout — there is no `engine.server`, the checkout ships no HTTP server.
`facet pull moss` clones MOSS-TTS at the pinned commit (`934d682`, about
15 MB of code) beside the model (about 11 GB): never clone it by hand.
The runner imports the pipeline in-process from `FACET_SOURCE_DIR`, and
`doctor` checks `moss_soundeffect_v2/` is there. `MOSS_DIR` remains only
for a manual run outside facet.

## The memory rule

A full GPU load of this model needs ~9 GB and spills into shared memory
on the 8 GB card, taking minutes per effect. The runner therefore never
does one: the pipeline loads on the CPU (`from_pretrained(device="cpu")`,
DiT tensors cast to bf16) and only the active stage moves to the GPU
(`engine.device = "cuda"`, `vram_management_enabled = True`). Before
loading, `run` estimates the staged peak (~4 GB, the bf16 text encoder
stage) and refuses with a plain error — reported as `runner_failed` — when
it cannot fit the card. `doctor` checks the GPU, the ~10 GB of RAM the CPU
stage needs, the pinned source checkout and the model files.

## Levelling

Every effect is levelled to its declared `target-lufs` (default **-23.0**,
the level for beds under voice; pass a louder target up to -10 for hits)
with the `ffmpeg` binary, in this order: a double 60 Hz high-pass dropping
the 10 to 20 Hz rumble MOSS renders, a gentle compressor (`acompressor`),
a loudness normalisation to the target (`loudnorm` at `TP=-1.5`, `LRA=11`),
and a true-peak ceiling (`alimiter` at `0.89`), rendered at 48 kHz. The cue
then measures within **0.1 LUFS** of the target; when it does not, up to
**four** trim passes add the missing gain (`volume` plus the same limiter
ceiling) until one lands within 0.1 LUFS, and the closest candidate wins
when none does.

A cue whose loudness cannot be measured (digital silence) keeps the first
pass and warns `cue loudness could not be measured (silence)`. A cue the
ceiling holds below the target warns `cue leveled to <measured> LUFS,
target <target>, after <n> trim passes`. Either warning rides in the run
result's top-level `warnings` list, next to `tool` and `assets`.

The asset records `post: "levelled"` with `lufs_before` (the generated
audio before any stage) and `lufs_after` (the returned cue); each is JSON
`null` when it is not finite. `verify` still passes a cue within
`lufs_tol = 1.0` LU of the target, and still records `peak_limited: true`
plus `metrics.reason` on a peak-limited cue below it.

## Steps, guidance and seed

Three optional inputs carry the generation knobs, so quality and creative
direction belong to the piece; a piece that sets none of them generates
exactly as before:

| input | type | default | range | sent as |
| --- | --- | --- | --- | --- |
| `steps` | integer | 100 | 1 to 200 | `num_inference_steps` |
| `guidance` | number | 4.0 | 0 to 20 | `cfg_scale` |
| `seed` | integer | 0 | 0 or more | the pipeline `seed` |

Fewer steps are faster but rougher: the ~40 s per effect is the 100-step
figure. `guidance` 0 is a valid value (no guidance). The asset records
the values used in `params`, and the seed used in its `seed` field.

## The event-count caveat

The model does not count events: asking for one click can give two.
Loudness, duration and peak verify; the count and the timbre are judged
by listening or by reading the spectrogram.

## Approved effects

Seven effects were approved on the reference machine:

- `coffee-morning`
- `bell-alert`
- `ui-click`
- `rain-window`
- `page-turn`
- `wood-steps`
- `whoosh-sweep`

## Fallback

Stable Audio Open stays out (licence plus acceptance). If MOSS stops
convincing, the fallback is a CC0 sound-effects library.

## Bundled examples

`facet example <capability> --run` copies the capability's example, with
every file it names, into a fresh folder and runs it there:

- `moss.sfx` — `examples/coffee-morning.toml`, `examples/bell-alert.toml`, `examples/ui-click.toml`, `examples/rain-window.toml`, `examples/page-turn.toml`, `examples/wood-steps.toml`, `examples/whoosh-sweep.toml`: `facet example moss.sfx --run`

The first run pulls the model; CPU only.
