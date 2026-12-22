---
name: qwen3tts
description: Spanish-first narration with Qwen3-TTS stock voices or consented cloning, verified by transcription.
---

# Qwen3TTS

Narrate text to WAV clips with Qwen3-TTS (`0.6B` or `1.7B`), normalise
their loudness, and verify every clip by transcribing it with
faster-whisper `small` and measuring the word error rate. One capability,
`qwen3tts.speak`, writing the `audio` kind. Spanish first, English second:
every stock speaker narrates both, with `Serena` as the default.

## When to use

- When the narration should sound like a modern neural voice rather than
  the CPU Kokoro one: Qwen3-TTS carries Spanish natively, with English as
  the second language.
- When a clip must be *judged*, not just heard: `verify` transcribes it
  and the run only passes while the word error rate stays under the
  threshold.
- When one voice must carry many lines: the `emotion` (or free-text
  `instruct`) direction colours the delivery without changing the speaker.
- To clone a specific person, use the cloning inputs — and only with that
  person's explicit consent (see the consent rule below). To transcribe
  existing audio instead, use `whisper.transcribe`, which lives in the
  same `voice` facet.

## Pieces

The lab's reference text, one Spanish clip (`examples/es.toml`):

```toml
capability = "qwen3tts.speak"

[inputs]
voice = "Serena"
language = "es"

[[inputs.clip]]
name = "bienvenida"
text = "Bienvenidos al laboratorio. Hoy probamos una voz nueva en español, clara y cercana."
```

The English companion (`examples/en.toml`):

```toml
capability = "qwen3tts.speak"

[inputs]
voice = "Ryan"
language = "en"

[[inputs.clip]]
name = "welcome"
text = "Welcome to the laboratory. Today we are trying a new English voice, clear and close."
```

Two clips mixing a per-clip `voice` and `speed` over the piece defaults:

```toml
[inputs]
voice = "Serena"
language = "es"
speed = 1.0

[[inputs.clip]]
name = "intro"
text = "Empezamos con la voz de serie."

[[inputs.clip]]
name = "rapida"
text = "Esta línea se dice más deprisa."
voice = "Aiden"
speed = 1.3
```

Run a piece with `facet run qwen3tts.speak <piece.toml> --out build/`; every
clip becomes `<name>.wav` beside the others, with its record. Without
`--out` the clips land in the piece's directory.

## Cloning consent

A voice may be cloned only from a sample its owner supplied for that
purpose — your own recording, or a sample handed over with explicit
permission to clone it. Never clone a stranger, a colleague who only
agreed to be recorded, or audio found anywhere else. Ask first; a
recording consent is not a cloning consent.

The piece declares the trail: `ref-audio` points at the three-second
sample (relative to the piece directory), `ref-text` carries its exact
transcript, and `consent = true` records the owner's yes. The run refuses
a cloning clip without all three, naming what is missing. Every cloned
clip writes `<name>.receipt.json` beside the WAV with the `profile`, the
`ref_text`, the `source` sample and the `consent` flag, so the run record
shows whose voice this was and where it came from.

## Judging the result

`verify` transcribes each clip with faster-whisper `small` (CPU, int8) and
reports `wer`, the word error rate against the text. A clip passes while
`wer` stays at or under `wer_max = 0.05` (one wrong word in twenty), its
peak sits above −40 dBFS, and it holds no run of digital silence (all-zero
samples) longer than 200 ms between its first and last non-silent sample
(a dropout, not a pause). The metric `digital_silence_run_ms` reports the
longest such run. The loudness target (`target-lufs`, default −16.0) is
what `run` normalises to, capped so the peak never exceeds −1.0 dBFS; the
record reports the `lufs` actually measured after normalisation.

`facet check <clip>.wav` re-verifies a clip already on disk from the
params its run record stored, with no piece rerun.

`facet preview <clip>.wav --json` writes `<clip>.wav.preview.json`. To fix
a failed clip, read `speech.alignment`: one row per word with `ref` (the
text), `hyp` (what whisper heard) and `op` (`ok`, `sub`, `del`, `ins`).
Then, in order of preference:

- a number Whisper wrote as digits → spell it out in the text;
- an acronym or symbol it mangled (`&`, `%`, units) → write it as words;
- one long sentence splitting into `del`/`ins` at its tail → cut it into
  two clips or lower the per-clip `speed`;
- re-run **only that clip**: edit the piece, keep the other clips' names,
  and re-run the piece — verified clips are re-synthesised, so shorten the
  piece to just the failing clip when the rest already passed.

## Pitfalls

- Cloning without `consent = true` (or without `ref-text`) is refused: the
  run fails naming the missing piece, and no WAV is written.
- The `model-size` picks the checkpoint pair: `0.6B` (about 1.8 GB VRAM)
  is the fast default, `1.7B` is higher quality and slower. Stock voices
  load the CustomVoice checkpoint, cloning loads the Base one.
- The package is `exclusive` (it uses every CPU core): `facet run` waits
  for the lock, so a queued run starts only when the previous one finishes.
- The first `facet pull qwen3tts` downloads several gigabytes (the two
  checkpoints of the chosen size plus the 486 MB whisper model); later
  runs are offline.
- Text with emoji, arrows, code identifiers or URLs fails the ear test:
  normalise numbers, units and symbols into words before synthesis, as
  with the Kokoro package.

The guidance above draws on public sources listed in
[references/sources.md](references/sources.md).
