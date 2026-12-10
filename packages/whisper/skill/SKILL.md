---
name: whisper
description: Transcripts and subtitles from audio on CPU, checked by the model's confidence or by the word error rate against reference text.
---
# Whisper

Transcribe an audio file on CPU with faster-whisper and get three
assets back: the transcript (`<name>.txt`), the subtitles (`<name>.srt`) and
the timed segments (`<name>.json`). One capability, `whisper.transcribe`,
belonging to the `voice` facet and writing the `text` kind. CPU only: nothing
CUDA is ever imported.

## When to use

- Transcribing narration, interviews or class recordings into text and
  subtitles, on a machine without a GPU.
- Checking what a voice clip actually says — including a Kokoro clip, which
  is the other direction of the same `voice` facet.
- Not for making speech: that is `kokoro.speak`, same facet, other direction.
- Not for translation or diarisation.

## Pieces

The lab's reference clip, transcribed in English with its text as the
reference (`examples/laboratory.toml`):

```toml
[inputs]
audio = "laboratory.flac"
language = "en"
name = "laboratory"
expect-text = "In this laboratory we test a locally generated English voice. We want to measure how clear it sounds, how long it takes, and how it compares with the voices we already use."
```

An interview in an unknown language, without a reference text — the WER is
simply not measured:

```toml
[inputs]
audio = "interview.m4a"
language = "auto"
name = "interview"
```

A clip full of names, with a glossary that tells the model how they are
spelled:

```toml
[inputs]
audio = "paso-a-produccion.m4a"
language = "es"
name = "paso-a-produccion"
glossary = "UniverLab, facetMedia, Canopy, ComfyUI, GitHub Actions."
```

Run a piece with `facet run whisper.transcribe <piece.toml> --out build/`;
without `--out` the three assets land in the piece's directory. `name` is the
base name of those assets: uppercase letters, spaces and underscores are
refused, so `s02-audio-final` is accepted where `S02-audio-final` is not. The
field is spelled `expect-text` because the core's field names never carry an
underscore.

## The model

`model` picks the Whisper size: `small` (the default), `medium` or
`large-v3`. Reach for a larger one when the recording is noisy, quiet or
the `small` transcript keeps failing `verify` on confidence — each step up
costs more RAM, more disk and more CPU time. `facet pull whisper` downloads
the model the piece asks for, so a piece that sets `model = "large-v3"`
pulls the 3 GB snapshot instead of the 490 MB `small` one; the receipt and
the preview record which model produced the transcript.

## The glossary

`glossary` is one string of at most 400 characters — the names, brands and
technical terms the recording says, spelled as they should appear:
`UniverLab`, `facetMedia`, `Canopy`, `ComfyUI`. The runner passes it to the
model as its `initial_prompt`, which **biases the spelling, not the content**:
it makes the model likelier to write `Canopy` where it would have guessed
`canopy`, but it never adds, removes or corrects what the audio says. A term
the audio never pronounces does not appear in the transcript. Keep it to the
words that are actually said and that a generic spelling would get wrong;
prose costs prompt room and buys nothing. Over 400 characters the run fails
with a plain error instead of a silently truncated prompt.

## Judging the result

`verify` reads the transcript with its sidecar and reports three things:

- `avg_logprob` — the mean of the segments' average log probability: how sure
  the model was of the words it chose. It must be at least `-1.0`; a value
  near zero is a clean transcription, a large negative one means the audio is
  noisy, quiet or in another language.
- `no_speech_share` — the share of segments the model judged non-speech. It
  must stay at or under `0.2`, so a clip of silence or music cannot pass as a
  transcript.
- `wer` — the word error rate against `expect-text`, at most `0.10`. It is
  `null` when the piece carries no reference text.

Give `expect-text` whenever the words are known: it is the only check that
compares the transcript with what was actually said. When it fails, read
`segments` in `<name>.json` — each has its `start_s`, `end_s`, `text`,
`avg_logprob`, `no_speech_prob` and its timed `words` — to find the stretch
that failed: a low `avg_logprob` or a high `no_speech_prob` names the exact
seconds to listen to, and the words show what the model substituted.

`facet preview <name>.txt` writes `<name>.txt.preview.json` (generic viewer)
with a summary like `9.6 s · en (0.99) · 28 words · WER 0 %` and the same
metrics as fields. The sidecar must sit beside the transcript.

## How it runs, fixed

The runner pins its decode setup, so there is no speed knob to turn —
quality first is the whole policy:

- Beam width is 5, the quality default. Public advice often lowers it for
  speed at a small accuracy cost; this runner keeps 5. Divergence: beam 5
  is kept against that public speed advice.
- Compute is int8 on CPU with no system `ffmpeg` in the path: faster-whisper
  decodes through its bundled libraries.
- The VAD filter is always on: silence is skipped before decoding, which cuts
  CPU time and is the main defence against the model inventing words over
  silence or music. There is no knob to turn it off.
- Timed words are always written — the subtitle pipeline downstream needs
  them — and that costs speed deliberately.

A future upgrade path, not today's behaviour: `large-v3-turbo` offers
near-equal accuracy at much higher speed and would suit this quality-first
setup if the package ever adds it.

## Pitfalls

- `language = "auto"` can pick the wrong language on short clips: a two-second
  clip has too little evidence. Name the language (`es`, `en`) when you know
  it.
- The package is `exclusive` (it uses every CPU core): `facet run` waits for
  the lock, so a queued run starts only when the previous one finishes.
- The first `facet pull whisper` downloads the model the piece asks for —
  about 490 MB for `small`, 1.5 GB for `medium`, 3.1 GB for `large-v3`, plus
  the environment; later runs are offline. Kokoro declares its own copy of
  the same `small` model: the two packages share the size, not the files.
- Keep `<name>.json` beside `<name>.txt`: `verify` and `preview` read the
  confidence and the timed segments from it.

The guidance above draws on public sources listed in
[references/sources.md](references/sources.md).
