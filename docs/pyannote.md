# pyannote

User-facing notes for the `pyannote` package (`facet = "voice"`,
`pyannote.diarize`, version `0.1.0`): high-accuracy speaker diarization on
CPU with the gated `pyannote/speaker-diarization-community-1` model, with
JSON and RTTM output and an exclusive Whisper/Cohere cross mode.

Requirements: CPU-only (`gpu = false`), `ram_gb = 6`, `disk_gb = 4`, Linux
(`platforms = ["linux"]`), and this package runs alone
(`exclusive = true`).

## Setup and gated access

`pyannote/speaker-diarization-community-1` is a gated Hugging Face repo:

1. Accept the model terms at
   `https://huggingface.co/pyannote/speaker-diarization-community-1`.
2. Create a read token at `https://huggingface.co/settings/tokens` and store
   it as `hf-token` with `facet auth login pyannote`.

`hf-token` is marked `required = false` in `package.toml` so the manifest
loads before login, but gated downloads fail without it. Run `doctor`
before the first diarization run to check access status up front.

## Inputs

`pyannote.diarize` accepts:

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `audio` | path | yes | — | WAV read directly; other formats decoded with bundled `imageio-ffmpeg` |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Writes `<name>.json` and `<name>.rttm` |
| `transcript` | path | no | — | Whisper or Cohere JSON sidecar (`segments[*].words[*]` with `start_s`, `end_s`, `word` or `text`, and optional `probability`); required in `exclusive` mode, refused in `standard` mode |
| `mode` | enum | no | `standard` (`standard`, `exclusive`) | `exclusive` attributes each transcript word to its speaker |
| `min-speakers` | integer | no | `1..20` | Integer only (booleans refused); set together with `max-speakers` and `<= max-speakers` |
| `max-speakers` | integer | no | `1..20` | Integer only (booleans refused); set together with `min-speakers` |

## Outputs and modes

Each run emits two `kind = "text"` assets:

- `<name>.json` (`application/json`): `name`, `sample_rate_hz`,
  `duration_s`, `speakers`, `overlap_segments`, `license`, and `segments`
  (each row has `start_s`, `end_s` rounded to milliseconds, `speaker` as
  `SPEAKER_00`, `SPEAKER_01`, ... in first-seen order, and `overlap`).
- `<name>.rttm` (`text/plain`): the same segments as RTTM `SPEAKER` lines.

The `license` object in `<name>.json` records:

```json
{
  "code": "MIT",
  "gated": true,
  "model": "pyannote/speaker-diarization-community-1",
  "model_spdx": "CC-BY-4.0"
}
```

Mode behavior:

- **`standard`** (default): selects the pipeline's `speaker_diarization`
  output (keeping overlapping spans as reported) and writes segments only.
  Passing a `transcript` input is refused.
- **`exclusive`**: selects `exclusive_speaker_diarization`, clips any
  remaining overlaps so every instant belongs to one speaker, and requires a
  `transcript` sidecar. Adds two keys to `<name>.json`:
  - `words`: each timed word with `word`, `start_s`, `end_s`, `speaker`, and
    `probability` when the sidecar included one.
  - `utterances`: consecutive same-speaker words grouped as `speaker`,
    `start_s`, `end_s`, and `words` (list of word strings).

Each word goes to the speaker whose segment overlaps it most; a word in a
silence gap falls back to the segment nearest its midpoint, so attribution
stays complete (`min_word_attribution = 1.0`).

## Verification, preview, and doctor

`verify` checks each JSON asset against the declared contract
(`boundary_tol_s = 0.15`, `min_word_attribution = 1.0`):

- At least one segment with valid bounds (`end_s > start_s`) and
  `SPEAKER_NN` labels in first-seen order.
- Exact `license` record (`code = "MIT"`,
  `model = "pyannote/speaker-diarization-community-1"`,
  `model_spdx = "CC-BY-4.0"`, `gated = true`).
- In `standard` mode, a `transcript` input and non-empty `words` or
  `utterances` in the JSON are refused.
- In `exclusive` mode, segments do not overlap, a `transcript` sidecar is
  required, every sidecar word appears in order with valid text/span and a
  declared speaker (`word_attribution = 1.0`), and `utterances` match
  consecutive same-speaker words.
- Segment count and speaker labels match a fresh diarization of the source,
  and every `start_s` and `end_s` boundary lies within `0.15` s.

`preview` writes `<asset>.preview.json` conforming to
`generic.schema.json` with `summary` and scalar `fields` (`duration_s`,
`speakers`, `segments`, `overlap_segments`, `license`, plus `words` and
`utterances` counts in `exclusive` mode).

`doctor` runs:

- `imports` (`quick`): checks `pyannote.audio`, `huggingface_hub`, `numpy`,
  `soundfile`, `pyloudnorm`, and `imageio_ffmpeg` (fix: `facet pull pyannote`).
- `gated_access` (`quick`): queries `HfApi.model_info` for
  `pyannote/speaker-diarization-community-1`, forwarding `hf-token` when
  stored; fails if the repo is unreachable or if it is gated with no token
  stored (fix: accept the model terms and run `facet auth login pyannote`).
- `cross_roundtrip` (`full`): crosses two synthetic segments with four words
  and checks full attribution into two utterances.

## Bundled examples

- `packages/pyannote/examples/diarize.toml` — diarizes the synthetic
  two-speaker fixture `two-speaker.wav` in `standard` mode. Copy with
  `facet example pyannote.diarize`.
- `packages/pyannote/examples/cross-whisper.toml` — crosses
  `two-speaker.wav` with `two-speaker-whisper.json` in `exclusive` mode.
- `packages/pyannote/examples/two-speaker-cohere.json` — Cohere Transcribe
  sidecar fixture for `two-speaker.wav` (timed words without `probability`).

## License

The package code and `pyannote-audio` are recorded as `MIT`, with
`huggingface-hub` (`Apache-2.0`), `imageio-ffmpeg` (`BSD-2-Clause`),
`numpy` and `soundfile` (`BSD-3-Clause`), and `pyloudnorm` (`MIT`) as
runtime dependencies. The model `pyannote/speaker-diarization-community-1`
is a gated repo under `CC-BY-4.0` (`commercial_use = true`,
`requires_acceptance = true`). See
`packages/pyannote/skill/references/sources.md`.
