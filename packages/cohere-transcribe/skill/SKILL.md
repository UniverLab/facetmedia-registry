---
name: cohere-transcribe
description: Transcripts, subtitles, timed words and forced alignment of a known text from audio on CPU with the Cohere Transcribe 2 models, checked by the word error rate or the aligned words.
---
# Cohere Transcribe

Two capabilities run the Cohere Transcribe 2 models on CPU through Hugging
Face transformers. `cohere-transcribe.transcribe` writes three assets from an
audio file: the transcript (`<name>.txt`), the subtitles (`<name>.srt`) and the
timed segments (`<name>.json`). `cohere-transcribe.align` times a text you
already have against the same audio and writes the same three files, plus the
words it could not time. Both belong to the `voice` facet and write the `text`
kind. CPU only, float32: nothing CUDA is ever imported.

## When to use

- Transcribing narration, interviews or class recordings into text and
  subtitles, on a machine without a GPU.
- Timing a script you already wrote (a narration, a subtitle file's text) onto
  its recording, so the words line up with the audio.
- Checking what a voice clip actually says — including a Kokoro clip, which
  is the other direction of the same `voice` facet.
- Not for making speech: that is `kokoro.speak`, same facet, other direction.
- Not for translation or diarisation.

## Pieces

The lab's reference clip, timed against its known text (`examples/sample.toml`):

```toml
[inputs]
audio = "sample.wav"
text = "The harbour crew tests the short-form pipeline end to end."
language = "en"
name = "sample"
```

A transcription of an unknown-language interview, without a reference text —
the WER is simply not measured:

```toml
[inputs]
audio = "interview.m4a"
language = "auto"
name = "interview"
```

A transcription checked against what was said, on the larger model:

```toml
[inputs]
audio = "keynote.wav"
language = "de"
model = "large"
name = "keynote"
expect-text = "Willkommen zur Konferenz."
```

Run a piece with `facet run cohere-transcribe.transcribe <piece.toml> --out build/`
or `facet run cohere-transcribe.align <piece.toml> --out build/`; without
`--out` the three assets land in the piece's directory. `name` is the base name
of those assets: uppercase letters, spaces and underscores are refused, so
`s02-audio-final` is accepted where `S02-audio-final` is not. The field is
spelled `expect-text` because the core's field names never carry an underscore.

## The models

`model` names the Transcribe 2 model: `nano` (450M parameters, the default) or
`large` (2B parameters, about 4.3 GB). A piece that sets `model = "large"`
pulls the large snapshot; the record and the preview name the model id that
produced the text. `facet pull cohere-transcribe` fetches the model the piece asks for, so
later runs are offline.

## Languages

Both capabilities take `ar`, `de`, `el`, `en`, `es`, `fr`, `it`, `ja`, `ko`,
`nl`, `pl`, `pt`, `vi` and `zh`. `transcribe` also takes `auto`, which lets the
model decide the language; `align` requires one of the fourteen. Chinese and
Japanese are timed per token; the other languages per word.

## The mode

For `transcribe`, `mode` is the model's transcript style: `clean` (the default)
removes disfluencies such as fillers and repetitions, `verbatim` keeps them.
The timed words always cover what the model heard.

For `align`, `mode` is how the known text is read: `literal` (the default)
aligns the text exactly as given, collapsing whitespace only. `clean` first
drops markdown marks (`#`, `*`, `_`, backticks), square brackets, link targets
in parentheses and blank lines, so `[harbour](https://…)` aligns as `harbour`.
Each word keeps the form it was written in.

## Judging the result

`verify` reads the file with its sidecar and reports:

- For `transcribe` — `words`, the timed words across every segment. It passes
  only when the transcript is not empty and every segment carries timed words
  whose times run in order. `wer` — the word error rate against `expect-text`,
  at most `0.10`; it is `null` when the piece carries no reference text.
- For `align` — `aligned_share`, the aligned words over all the words of the
  text, and `unaligned`, the count of words the aligner could not time. It
  passes only when nothing is unaligned, the times run in order and the text
  has at least one word.

The model gives no per-segment confidence, so there is nothing else to measure.

`facet preview <name>.txt` writes `<name>.txt.preview.json` (generic viewer)
with a summary like `9.6 s · en · 28 words · WER 0 %` and the same metrics as
fields. The sidecar must sit beside the transcript.

## How it runs, fixed

- The model loads offline from the pulled snapshot, in float32, on the CPU.
- The bundled FFmpeg (inside the av wheels) decodes the audio and resamples it
  to 16 kHz mono before it reaches the model; there is no system `ffmpeg` in
  the path.
- `transcribe` decodes greedily with the model's own prompt, the piece's
  language and transcript mode, and reads the word times from the alignment
  logits of the same encoder pass.
- `align` runs the encoder once without decoding and times the text against
  the logits.
- Words are grouped into segments on pauses (a stretch without one is cut into
  cues of at most 30 words); the timed sidecar is always written, because the
  subtitle pipeline downstream needs it.

## Pitfalls

- `language = "auto"` can pick the wrong language on short clips: a two-second
  clip has too little evidence. Name the language when you know it.
- `align` refuses `auto`: the text has to say which language it is in.
- The package is `exclusive` (it uses the CPU cores): `facet run` waits for the
  lock. The `large` model needs about 12 GB of RAM to load.
- Keep `<name>.json` beside `<name>.txt`: `verify` and `preview` read the timed
  segments from it.

The guidance above draws on public sources listed in
[references/sources.md](references/sources.md).
