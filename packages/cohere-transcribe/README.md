# cohere-transcribe

Cohere Transcribe 2 on CPU through Hugging Face transformers, in two
capabilities:

- `cohere-transcribe.transcribe` writes `<name>.txt`, `<name>.srt` and
  `<name>.json` from an audio file: the transcript, the subtitles and the timed
  words, in the same shape `whisper.transcribe` writes, so `whisper-subs`,
  `hyperframes.narrated` and `video-ops.burn-subs` use it unchanged.
- `cohere-transcribe.align` times a text you already have (the script) against
  the same audio, and writes the same three files plus the words it could not
  time.

Both run on CPU in float32 — the runner never imports anything that needs a GPU.
It belongs to the **`voice`** facet and writes the **`text`** kind, so the
transcript shows through the generic viewer.

## Models

| Model id | Hugging Face repo | Size | Piece value |
|----------|-------------------|------|-------------|
| `cohere-transcribe-2-nano` | `CohereLabs/cohere-transcribe-2.0-nano` | 450M parameters, about 915 MB | `nano` (default) |
| `cohere-transcribe-2` | `CohereLabs/cohere-transcribe-2.0` | 2B parameters, about 4.3 GB | `large` |

Both are Apache-2.0 and need no acceptance. `facet pull cohere-transcribe`
fetches the model the piece asks for; later runs are offline.

## Languages

Both capabilities take the same fourteen languages: `ar`, `de`, `el`, `en`,
`es`, `fr`, `it`, `ja`, `ko`, `nl`, `pl`, `pt`, `vi` and `zh`. `transcribe` also
takes `auto`, which lets the model decide the language; `align` requires one of
the fourteen. Chinese and Japanese are timed per token, every other language per
word.

## Piece fields

The fields below are what `facet describe cohere-transcribe.transcribe --json`
and `... align --json` report for this manifest.

`cohere-transcribe.transcribe`:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `audio` | path | yes | — | any format the bundled FFmpeg decodes: WAV, FLAC, MP3, OGG, M4A |
| `language` | enum | no | `auto` | `auto` or one of the fourteen codes; `auto` passes no language to the model |
| `model` | enum | no | `nano` | `nano` or `large` |
| `name` | string | yes | — | matches `[a-z0-9][a-z0-9-]*`; writes `<name>.txt`, `<name>.srt`, `<name>.json` |
| `expect-text` | string | no | — | what was said, when known; enables the WER check |
| `mode` | enum | no | `clean` | `verbatim` or `clean`, passed to the model as its transcript mode |

`cohere-transcribe.align`:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `audio` | path | yes | — | the audio the text was spoken over |
| `text` | string | yes | — | the known script, as written |
| `language` | enum | yes | — | one of the fourteen codes; there is no `auto` when aligning |
| `model` | enum | no | `nano` | `nano` or `large` |
| `name` | string | yes | — | as for `transcribe` |
| `mode` | enum | no | `literal` | `literal` aligns the text as given, whitespace collapsed; `clean` drops markdown marks, link targets and blank lines first, and each word keeps its written form |

The core's field names never carry an underscore (`manifest._NAME_RE`), so the
piece spells the reference text `expect-text`.

## Assets

One run writes three assets, each with its own record:

- `<name>.txt` — the transcript, one segment per line. Its properties are
  `language`, `duration_s`, `segments`, `words` and `model` (the model id).
  `inputs = [audio]`, so the audio's hash enters the record; `seed = null`;
  `tool = {"name": "transformers", "version": "5.27.1"}`.
- `<name>.srt` — one cue per segment, `HH:MM:SS,mmm`, `application/x-subrip`.
- `<name>.json` — `language` (the code you named; null under `auto`, because the
  model does not report the language it detected), `language_probability` (null: the
  model gives no detection score), `duration_s`, `model`, `device` (`"cpu"`) and `segments`
  (`start_s`, `end_s`, `text`, and `words` with `start_s`, `end_s`, `word`).
  An `align` sidecar adds `unaligned_words`: one `{word, alignment_error}` per
  word the aligner could not time.

The model gives no confidence, so the sidecar carries no `avg_logprob`,
`no_speech_prob` or word `probability`.

## Verification and doctor

`verify` reads the transcript with its sidecar and loads no model.

For `transcribe` the transcript passes when all of the following hold:

- it is not empty;
- the sidecar has at least one segment, every segment carries at least one
  word with its timestamps, and the word times never run backwards;
- when `expect-text` is given, the word error rate against it is at most
  `wer_max = 0.10`.

For `align` the script passes when every word is timed, the times run in order,
no word is listed in `unaligned_words`, and there is at least one word. It
reports `aligned_share`: the aligned words over all the words of the text.

The word error rate normalises as Kokoro does (`lib/textnorm.py`, copied into
the environment as `facet_lib.textnorm`).

`doctor` checks the imports (`transformers`, `torch`, `av`), the model
directories against their manifest byte sizes, and at `full` depth that the
model loads on CPU and transcribes a second of silence.

## Requirements

Linux, no GPU (`gpu = false`): CPU only, 12 GB RAM and 10 GB disk. The package is
`exclusive`: a run waits for the machine's cores. The model runs in float32.
Dependencies: `transformers[torch,audio]` (Apache-2.0), `torch` 2.11.0 (BSD-3-Clause)
and `torchaudio` 2.11.0 (BSD-2-Clause), both as `+cpu` builds from
https://download.pytorch.org/whl/cpu, and `av` (BSD-3-Clause, with FFmpeg under
LGPL-2.1-or-later).

## Examples

`examples/sample.toml` runs `align` on the package's sample audio with a short
text:

```toml
[inputs]
audio = "sample.wav"
text = "The harbour crew tests the short-form pipeline end to end."
language = "en"
model = "nano"
name = "sample"
mode = "literal"
```
