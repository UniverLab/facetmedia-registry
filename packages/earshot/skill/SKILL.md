---
name: earshot
description: Deterministic offline SFX and foley in pure Python, normalised to a loudness target.
---
# earshot

Sound effects and foley cues from an English description, rendered by a
seeded pure-Python synth (**MIT**, commercial use allowed) with no model,
no GPU and no network. One capability, `earshot.sfx`, writing the `audio`
kind at 48 kHz mono.

## When to use

- `earshot.sfx` for a described effect — an ambience bed, a notification
  chime, a UI click, a whoosh, a door knock — described in English, at
  most 30 s.
- The machine needs nothing special: the synth is numpy plus the
  registry's audio helpers, about 2 GB of RAM, no GPU, no model download.
  One render takes seconds, not minutes.
- `EARSHOT_OFFLINE=1` enforces offline mode: the runner replaces the
  socket constructors with a raising shim before rendering, so any network
  call fails fast instead of hanging. The synth makes no network calls
  either way.
- Use `moss` instead when a described effect needs a neural render with
  real recorded texture; use `earshot` when the cue must be reproducible,
  offline, or cheap.

## Pieces

One cue per piece: a `description` in English, `seconds` up to 30, a
`name` matching `[a-z0-9][a-z0-9-]*` and an optional `target-lufs`.

```toml
[inputs]
description = "Rain falling on a window with distant thunder, steady and soft"
seconds = 8
name = "rain-window"
seed = 0
```

`name` writes `<name>.wav` beside the piece. `target-lufs` defaults to
-23.0, the level for beds under voice; pass a louder target (up to -10)
for hits that must cut through.

The last line is optional and shows the default: `seed` (0 or more) makes
the cue reproducible — the same seed with the same inputs renders the
same bytes. The asset records the values used in `params` and the seed
used in `seed`.

## Seed policy

Deterministic first: the runner builds one `numpy.random.default_rng`
from `[seed, sha256(description)]` and draws every random value (partial
phases, the noise bed) from that single stream in a fixed order, so the
same seed with the same inputs renders a byte-identical WAV. A different
seed, or any change to the description, renders different bytes. There
are no diffusion steps to tune: vary the words or the seed.

Five families cover the work, picked from the description's keywords:
chime (bell, chime, tone, ring, alert, ding), ambience (rain, wind,
water, sea, fire, crowd, room, storm), sweep (whoosh, sweep, riser,
pass, fly), impact (knock, door, thud, hit, slam, crash, boom, step)
and click (click, switch, key, type, snap, latch). Anything else renders
as texture: layered partials under a slow tremolo. Name the material,
the action and the setting together (`rain drumming on a tin roof`, `a
van braking on wet asphalt`, `keys turning in a stiff lock`); a bare
noun gives the synth little to build from.

## Judging the result

`verify` measures the WAV's integrated loudness and passes while it sits
within 1 LU of `target-lufs`. Every render is normalised to that target
before it is recorded, and the asset carries `post: "normalised"` with
`lufs_before` and `lufs_after` (each JSON `null` when not measurable). A
transient-heavy cue may sit below the target, held at the peak ceiling;
`verify` fails it and records `peak_limited: true` plus
`metrics.reason`. See `Normalising` in [the package README](../README.md)
for the receipt fields. `facet preview <name>.wav --json` writes the
waveform and momentary loudness for the audio viewer.

One approved cue ships as a runnable piece: `examples/render.toml`. The
piece shape is in [references/descriptions.md](references/descriptions.md).

## Pitfalls

- Descriptions stay in English and never state the duration; the synth
  renders exactly `seconds`.
- `seconds` above 30 is refused: the synth renders at most 30 s.
- `seed` is the only randomness control: the same seed with the same
  inputs is byte-identical, so a cue that sounds wrong at one seed wants
  new words or a new seed, never a re-run hoping for drift.
- Event count is approximate: asking for one click renders a pattern of
  them across the cue, so listen to the WAV — loudness and duration
  verify, timbre is judged by ear.

The guidance above draws on public sources listed in
[references/sources.md](references/sources.md).
