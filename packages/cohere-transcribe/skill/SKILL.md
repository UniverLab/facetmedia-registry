---
name: cohere-transcribe
description: Transcripts and subtitles from audio on CPU with the Cohere Transcribe 2 Nano model, checked by the word error rate against reference text.
---
# Cohere Transcribe

Transcribe an audio file on CPU with the Cohere Transcribe 2 Nano model,
run offline through sherpa-onnx, and get three assets back: the transcript
(`<name>.txt`), the subtitles (`<name>.srt`) and the timed segments
(`<name>.json`). One capability, `cohere-transcribe.transcribe`, belonging
to the `voice` facet and writing the `text` kind. CPU only: nothing CUDA is
ever imported.

## When to use

- Transcribing narration, interviews or class recordings into text and
  subtitles, on a machine without a GPU.
- Checking what a voice clip actually says — including a Kokoro clip, which
  is the other direction of the same `voice` facet.
- Not for making speech: that is `kokoro.speak`, same facet, other direction.
- Not for translation or diarisation.

## Pieces

The lab's reference clip, transcribed in English with its text as the
reference (`examples/sample.toml`):

```toml
[inputs]
audio = "sample.wav"
language = "en"
name = "sample"
expect-text = "The harbour crew tests the short-form pipeline end to end."
```

An interview in an unknown language, without a reference text — the WER is
simply not measured:

```toml
[inputs]
audio = "interview.m4a"
language = "auto"
name = "interview"
```

A clip where the model's bracketed markers should stay on the page, exactly
as heard:

```toml
[inputs]
audio = "field-notes.wav"
language = "en"
name = "field-notes"
mode = "verbatim"
```

Run a piece with `facet run cohere-transcribe.transcribe <piece.toml> --out build/`;
without `--out` the three assets land in the piece's directory. `name` is the
base name of those assets: uppercase letters, spaces and underscores are
refused, so `s02-audio-final` is accepted where `S02-audio-final` is not. The
field is spelled `expect-text` because the core's field names never carry an
underscore.

## The model

`model` names the Transcribe 2 snapshot: `nano` is the only value today and
the default. It is the small on-device snapshot (under 1 GB), reserved for
the full 2B model later — a piece that sets `model = "nano"` pulls the Nano
snapshot, and the receipt and the preview record which model produced the
transcript. Downloads happen through `facet pull cohere-transcribe`, which
fetches the model the piece asks for, so later runs are offline.

## The mode

`mode` picks the transcript's surface: `clean` (the default) drops bracketed
non-speech markers such as `[music]` or `[silence]` and collapses extra
whitespace; `verbatim` keeps the model's text untouched, markers included.
The mode changes the surface only — the timed words in `<name>.json` always
cover what the model heard, and `verify` compares against `expect-text`
either way.

## Judging the result

`verify` reads the transcript with its sidecar and reports two things —
the Nano backend exposes no per-segment confidence, so there is nothing
else to measure:

- `words` — the timed words across every segment. The transcript passes only
  when it is not empty and every segment carries at least one word with its
  timestamps, so a clip of silence or music cannot pass as a transcript.
- `wer` — the word error rate against `expect-text`, at most `0.10`. It is
  `null` when the piece carries no reference text.

Give `expect-text` whenever the words are known: it is the only check that
compares the transcript with what was actually said. When it fails, read
`segments` in `<name>.json` — each has its `start_s`, `end_s`, `text` and
its timed `words` — to find the stretch that failed, and listen to those
exact seconds.

`facet preview <name>.txt` writes `<name>.txt.preview.json` (generic viewer)
with a summary like `9.6 s · en · 28 words · WER 0 %` and the same metrics as
fields. The sidecar must sit beside the transcript.

## How it runs, fixed

The runner pins its decode setup, so there is no speed knob to turn —
quality first is the whole policy:

- The Nano snapshot decodes through sherpa-onnx with the CPU provider only,
  one whole-clip stream per run.
- The bundled FFmpeg (inside the av wheels) decodes the audio and resamples
  it to 16 kHz mono before it reaches the model; there is no system `ffmpeg`
  in the path.
- Timed words come from the backend's token timestamps, grouped into words
  and split into segments on pauses (a stretch without one is cut into cues
  of at most 30 words); they are always written — the subtitle pipeline
  downstream needs them.
- The piece's `language` reaches the recognizer (`auto` lets the backend
  detect it, `es` and `en` name it) and picks the normalisation the WER uses.

## Pitfalls

- `language = "auto"` can pick the wrong language on short clips: a two-second
  clip has too little evidence. Name the language (`es`, `en`) when you know
  it.
- The package is `exclusive` (it uses every CPU core): `facet run` waits for
  the lock, so a queued run starts only when the previous one finishes.
- The first `facet pull cohere-transcribe` downloads the Nano snapshot —
  about 580 MB — plus the environment; later runs are offline.
- Keep `<name>.json` beside `<name>.txt`: `verify` and `preview` read the
  timed segments from it.

The guidance above draws on public sources listed in
[references/sources.md](references/sources.md).
