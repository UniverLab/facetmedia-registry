# cohere-transcribe

Transcripts, subtitles and timed words from an audio file on CPU: `facet run
cohere-transcribe.transcribe` writes `<name>.txt`, `<name>.srt` and
`<name>.json` with the Cohere Transcribe 2 Nano model — `nano`, the shipped
on-device snapshot — run offline through sherpa-onnx, and verifies the
transcript by its timed words and, when the piece carries the text that was
said, by the word error rate against it. It belongs to the **`voice`**
facet — Kokoro speaks, this listens — and writes the **`text`** kind, so
its transcript shows through the generic viewer. CPU only: the runner never
imports anything that needs a GPU.

## Piece fields

The fields below are what `facet describe cohere-transcribe.transcribe --json`
reports for this manifest.

`cohere-transcribe.transcribe` — transcript, subtitles and timed words from
an audio file on CPU with the Nano model, checked by optional reference
text:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `audio` | path | yes | — | any format the bundled FFmpeg decodes: WAV, FLAC, MP3, OGG, M4A |
| `language` | enum | no | `auto` | `auto`, `es`, `en`; `auto` lets the backend detect it |
| `model` | enum | no | `nano` | `nano` only, the shipped snapshot reserved for the full 2B model later |
| `name` | string | yes | — | matches `[a-z0-9][a-z0-9-]*`; writes `<name>.txt`, `<name>.srt`, `<name>.json` |
| `expect-text` | string | no | — | what was said, when known; enables the WER check |
| `mode` | enum | no | `clean` | `verbatim`, `clean`; `clean` drops bracketed non-speech markers |

The core's field names never carry an underscore (`manifest._NAME_RE`), so the
piece spells the reference text `expect-text`, exactly as Kokoro spells
`target-lufs`.

## Assets

One run writes three assets, each with its own record:

- `<name>.txt` — the transcript, one segment per line. It is the asset that
  carries the verification, and its properties are `language`,
  `duration_s`, `segments` (how many), `words` (timed words) and `model`
  (the piece's `nano`). `inputs = [audio]`, so the audio's hash enters the
  record; `seed = null`; `tool = {"name": "sherpa-onnx", "version": "2.0.4"}`.
- `<name>.srt` — one cue per segment, `HH:MM:SS,mmm`, `application/x-subrip`.
- `<name>.json` — `language`, `duration_s`, `model` and `segments`
  (`start_s`, `end_s`, `text`, and `words` with `start_s`, `end_s`, `word`),
  `application/json`. This is where the timed data lives. The Nano backend
  exposes no per-segment confidence, so the sidecar carries none.

The subtitles and the sidecar are derived: `verify` passes them when they
parse to at least one cue or segment.

## Verification and doctor

`verify` reads the transcript with its sidecar: decoding already happened at
run time, so verify loads no model. The transcript passes when all of the
following hold:

- it is not empty;
- the sidecar parses to at least one segment, and every segment carries at
  least one word with its timestamps;
- when `expect-text` is given, the word error rate against it is at most
  `wer_max = 0.10`.

The metrics are `language`, `words`, `words_per_minute`, `wer` (null without
a reference) and `model` (the sidecar's, `nano` for sidecars written before
the field existed), under `verifier = "cohere-nano@7c4a1d9"`. The word error
rate normalises exactly as Kokoro does — lowercase, accents stripped,
thousands dots dropped, Spanish numbers spelled into words, with the piece's
`language` when it is named and the detected one under `auto` — because the
normalisation and the WER come from the registry's `lib/textnorm.py`, copied
into the environment as `facet_lib.textnorm` (the `uses = ["textnorm"]` entry
in the manifest).

`run` resolves the piece's `model` (`nano` when absent) to its manifest id
and decodes the whole clip in one stream: the bundled FFmpeg resamples the
audio to 16 kHz mono, the recognizer hears `language` (empty for `auto`,
which lets the backend detect it) with the `transcribe` task on the CPU
provider, and the words are grouped from the backend's token timestamps and
split into segments on pauses (a stretch without one is cut into cues of at
most 30 words). The piece's `mode` then sets the surface:
`clean` drops bracketed non-speech markers and extra whitespace, `verbatim`
keeps the model's text untouched.

`facet preview <name>.txt` writes `<name>.txt.preview.json` (the generic
schema) with a one-line summary such as
`10.6 s · en · 32 words · WER 0 %` and `fields` holding the properties and
the metrics. The timed segments stay in `<name>.json`; the preview never
copies them. The sidecar must sit beside the transcript for the preview to
read it.

`facet doctor cohere-transcribe` runs the package's own checks:

- `imports` (quick): `sherpa_onnx` and `av` import, with versions.
- `models` (quick): the `cohere-nano-transcribe` entry exists with the byte
  size the manifest claims.
- `transcribe` (full): the model loads on CPU and transcribes a generated
  1 s silent WAV in a temporary directory without error, timed in the detail.

Every failing check names `facet pull cohere-transcribe` as its fix.

## Licences

The tool chain is sherpa-onnx (Apache-2.0), onnxruntime (MIT), av
(BSD-3-Clause), the FFmpeg bundled in the av wheels (LGPL-2.1-or-later).
FFmpeg runs isolated in the package environment as a library of the runner
— uv downloads it from PyPI, facet distributes nothing of it — and it does
not license the audio it decodes.

The model, Cohere Transcribe 2 Nano, is **Apache-2.0**: commercial use
allowed, no acceptance step. The piece's `model` input picks the snapshot a
run loads; the record names it.

## Machine cost

`requirements` in the manifest: **no GPU**, **6 GB RAM**, **4 GB disk**
(the Nano snapshot plus the environment), `exclusive = true` — the runner
uses every CPU core, so `facet run` waits for the lock — on `linux`. The
first `facet pull cohere-transcribe` downloads the Nano snapshot — about
580 MB — plus the environment; later runs are offline.

## Example

`examples/sample.wav` is a 1 s test tone at 16 kHz mono (32 KB), and
`examples/sample.toml` transcribes it in English with the reference text:

```toml
capability = "cohere-transcribe.transcribe"

[inputs]
audio = "sample.wav"
language = "en"
model = "nano"
name = "sample"
mode = "clean"
expect-text = "The harbour crew tests the short-form pipeline end to end."
```
