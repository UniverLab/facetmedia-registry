# Descriptions and piece shapes for `earshot.sfx`

One `.toml` is one cue. The description is the whole style control: it is
English, and the synth renders exactly `seconds`, so the length never
goes into the text.

## Piece shape

```toml
[inputs]
description = "Rain falling on a window with distant thunder, steady and soft"
name = "rain-window"
seconds = 8
seed = 0
```

- `description` — English, required. Describe the sound, not the duration:
  the runner renders exactly `seconds`.
- `name` — required, matches `[a-z0-9][a-z0-9-]*`; the runner writes
  `<name>.wav` at 48 kHz mono.
- `seconds` — required, seconds of cue, at most 30.
- `target-lufs` — optional, defaults to -23.0 for beds under voice; pass a
  louder target (up to -10) for hits that must cut through.
- `seed` — optional, 0 or more, default 0. The same seed with the same
  inputs renders the same bytes. The asset records the values used in
  `params` and the seed used in `seed`.

## Description anatomy

Describe one scene, not a label: name the material, the action and the
setting together (`rain drumming on a tin roof`, `a van braking on wet
asphalt`, `keys turning in a stiff lock`). A bare noun — `whoosh`,
`click` — gives the synth little to build from, and a described physical
source (a bell struck, a button pressed, a door pulled shut) lands closer
to the intent than the abstract label for the sound.

## Families

The runner reads keywords from the description and renders the first
family that matches; anything else renders as texture.

- `chime` — bell, chime, tone, ring, alert, ding. Fast attack, long
  decay, tone-heavy partials.
- `ambience` — rain, wind, water, sea, fire, crowd, room, storm. Slow
  attack, steady sustain, noise-heavy bed.
- `sweep` — whoosh, sweep, riser, pass, fly. A swell up and down over the
  cue with a sweeping filter.
- `impact` — knock, door, thud, hit, slam, crash, boom, step. Instant
  attack, fast decay, low thump plus noise burst.
- `click` — click, switch, key, type, snap, latch. A pattern of short
  decaying pings across the cue.
- `texture` — the fallback. Layered partials under a slow tremolo.
