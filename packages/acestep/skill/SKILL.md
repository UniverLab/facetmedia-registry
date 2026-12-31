---
name: acestep
description: Instrumental background beds from an English caption with ACE-Step 1.5, at most 30 s, checked by duration and peak.
---
# ACE-Step 1.5

Compose an instrumental bed from one English caption with ACE-Step 1.5 (**MIT**,
commercial use allowed), rendered through ComfyUI's own ACE-Step 1.5 nodes.
The bed sits under narration, so it is always instrumental: a caption that
asks for voice is refused, and the lab discarded sung music forever. Every
piece renders the same fixed six-part structure (`[Intro]`, `[Verse]`,
`[Chorus]`, `[Bridge]`, `[Chorus]`, `[Outro]`), whatever the caption; the
caption itself goes in the flow tags.

## When to use

- XL (4B DiT, 12 steps, cfg 7) needs >=12 GB VRAM; 8 GB lab cannot run it; default is 2b (turbo, 8 steps, cfg 1).
- `acestep.bed` for a background bed under narration: one acoustic style
  named in English, at most 30 s per piece. 14 to 44 s per 30 s track on
  the reference GPU.
- Ask for acoustic instruments and end the caption with `No drums, no
  percussion, no bass beat, no synthesizers`: without that guidance the
  model loads bass and kick, and about 60 % of the energy lands below
  120 Hz.
- Never for sung music. The lab discarded sung music forever: only ambience
  and emotional filler. The runner refuses a caption naming a voice, vocal,
  vocalist, sing, singer, singing, sung, choir, lyrics, rap, chant or speech.

## Pieces

One bed per piece: a `caption`, a `name` and a `duration` in seconds, with
optional `target-duration`, `seed`, `steps`, `guidance`, `bpm`, `key`,
`time-signature` and `tier`.

`tier` selects the flow's steps and cfg: `2b` (the default, ACE-Step 1.5
turbo, 8 steps, cfg 1) or `xl` (the 4B DiT, higher fidelity, 12 steps,
cfg 7, needs >=12 GB VRAM; the 8 GB lab machine cannot run it, and
`doctor` refuses it naming the `2b` fallback).

```toml
[inputs]
caption = "Lively, joyful Baroque chamber orchestra piece in the style of a Vivaldi allegro. Bright strings playing fast staccato and spiccato runs, harpsichord continuo, playful solo violin and flute melodies. Energetic, festive and elegant. Acoustic instruments only. No drums, no percussion, no bass beat, no synthesizers, no electronic sounds."
name = "baroque-allegro"
duration = 30
```

`name` matches `[a-z0-9][a-z0-9-]*` and writes `<name>.wav` beside the piece.
`duration` is at most 30.

For beds longer than 30 s:

- `target-duration` (seconds, above 30 and up to 300) builds a bed longer than
  30 s from one 30 s render, by chaining its musical body with 1 s crossfades
  and a 1.2 s fade out.
- `duration` must then be 30 (and `ffmpeg` must be on `PATH`).
- Verification fails when a silence of 0.5 s or more (below -50 dB) starts
  before the target minus 1.2 s.
- Known limit: the body is cut only at silence, so a decaying ACE-Step outro
  that stays above -50 dB can repeat mid-bed.

A bed is reproducible from its `seed`: the same seed regenerates the same
bed. `seed` defaults to 0 and names the first attempt; retries step it up
by one. `steps` and `guidance` default to the tier's steps and cfg, and a set
value wins. `bpm` (30 to 300), `key` (for example `C major`) and
`time-signature` (one of `2/4`, `3/4`, `4/4`, `6/8`) are unset by default,
and an unset one keeps the flow default. On an interior silence the run
retries with `seed` + 1, up to three retries, and records every seed tried
in `seeds_tried`.

Both approved pieces ship as examples, each with its WAV:
`examples/baroque-allegro.toml` (major, Vivaldi-style allegro) and
`examples/romantic-nocturne.toml` (minor, solo piano and string quartet).
Their captions, and the piece shape above, are in
[references/captions.md](references/captions.md).

## Writing the caption

The caption is a tag list, not a sentence: lead with the genre, then the
instruments, then the mood, then the tempo, 3 to 7 comma-separated units in
that order. Front-load the words that carry the control, keep to one or two
genres plus one mood, and turn exclusions into negatives at the end where
the no-drums line already sits (`no guitars`, `no harsh distortion`). Never
write a `no vocals` tag: `vocal` and `voice` are refused words, and the
fixed six-part lyrics the flow always encodes are what keep the bed
instrumental. The approved captions below read longer than seven tags, but
their units are still genre, instruments, mood and exclusions; adding
adjectives inside a unit is fine, inventing a second genre is not.

Name the tempo in the caption text as well as in `bpm` (`slow tempo`,
`95 BPM`): the caption's tempo words and the numeric field both steer the
beat, and a bed that states its tempo twice lands closer to the intent.
Never pair tags that contradict each other — `ambient, metal`, `lofi,
orchestral` — because the model splits the difference and lands on
neither. For a fusion, name one primary genre and one secondary influence
(`jazz, light bossa nova`) and stop there; more words never repair a
caption that fights itself.

The flow encodes with English lyrics fixed to the six-part structure,
`generate_audio_codes = true`, `cfg_scale = 2`, `temperature = 0.85`,
`top_p = 0.9`, `top_k = 0` and `min_p = 0`: there is no per-piece lyric or
vocal switch to set.

The pinned flow is the turbo one, so 8 steps at cfg 1 is the default and
recommended count; the `xl` tier runs 12 steps at cfg 7. An explicit `steps`
or `guidance` value wins over the tier default.

Seeds are how a caption is iterated: keep one approved `seed` fixed while
the caption changes, so each edit is the only moving part; pin the seed of
the take you approve, so the bed can be regenerated; and step the seed only
to explore alternatives. The two approved pieces in `references/` record the
seeds the lab rendered them at.

Divergence: public ACE-Step guides tune songs of up to ten minutes on the
base checkpoint; facet caps a piece at 30 s and pins the turbo checkpoint,
because a bed only has to sit under a narration line.

## Judging the result

`verify` opens the WAV and passes when its duration is within 1 s of
`duration` (or `target-duration` when set), its peak sits above -40 dBFS and
no interior silence of 2 s or more below -45 dB survives, reporting the
silence under `interior_silence_s`. When `target-duration` is set, `verify`
also fails if a silence of 0.5 s or more starts before `target-duration`
minus 1.2 s. The run limits the bed so its peak lands on -1 dBFS (quieter
audio is never amplified) and records `duration_s`, `sample_rate_hz`, `lufs`
and `peak_dbfs`; the preview serves the waveform and loudness in the
audio viewer.

The lab's verdict on the audio decides what to accept:

- **Rejected:** lo-fi and Latin pop, both ~60 % of the energy below 120 Hz,
  with the "instrumental" one sounding like synthetic lo-fi hip-hop.
- **Approved:** acoustic classical, no percussion, 2.5-16 % low energy. The
  approved tracks are `baroque-allegro.wav` and `romantic-nocturne.wav`,
  which ship beside their pieces in `examples/`.
- **Discarded forever:** sung music.

Under narration the bed is the landed `narrado` contract: the bed lands
with its peak on -1 dBFS, the voice goes through ffmpeg `normalize` with
`target-lufs = -16.0` and `true-peak-db = -1.5`, then ffmpeg `mix` lays the
voice over the bed with `ducking = true`, `duck-db = -12.0` and
`target-lufs = -16.0`, as in `packages/ffmpeg/examples/normalize.toml` and
`mix.toml`.

## Pitfalls

- One heavy job at a time: the package needs an 8 GB NVIDIA or AMD GPU
  exclusively, 16 GB of RAM and 24 GB of disk.
- The first `facet pull acestep` clones the pinned ComfyUI and fetches the
  four checkpoints (about 10 GB; the first run needs network). A missing
  checkout or a model with the wrong byte count names `facet pull acestep`
  as its fix.
- Without ffmpeg on `PATH` the silence retry is skipped: a single attempt
  is kept and `verify` skips the silence check. With `target-duration`,
  ffmpeg is required and its absence refuses the run.
- A caption without the no-drums guidance comes back with a bass and kick
  under 120 Hz and ~60 % of the energy there; the caption decides the style.
- Measure loudness and peak, but judge timbre by ear: a bed can sit at the
  right level and still be the wrong instrument.

The guidance above draws on public sources listed in
[references/sources.md](references/sources.md).
