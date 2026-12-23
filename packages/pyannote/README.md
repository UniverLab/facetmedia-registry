# pyannote — high-accuracy speaker diarization

User-facing notes for the `pyannote` package (`facet = "voice"`,
`pyannote.diarize`, version `0.1.0`): high-accuracy speaker diarization on
CPU with the gated `pyannote/speaker-diarization-community-1` model, with
JSON and RTTM output.

Requirements: CPU-only (`gpu = false`), `ram_gb = 6`, `disk_gb = 4`, Linux
(`platforms = ["linux"]`). The model is gated: accept its terms at
`https://huggingface.co/pyannote/speaker-diarization-community-1` and store
an `hf-token` read token before the first run; `doctor` reports access
status before any run. This package runs alone (`exclusive = true`).

## Inputs

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `audio` | path | yes | — | WAV read directly; other formats decoded with bundled `imageio-ffmpeg` |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Writes `<name>.json` and `<name>.rttm` |
| `transcript` | path | no | — | Whisper or Cohere JSON sidecar with timed words; required in exclusive mode, refused in standard mode |
| `mode` | enum | no | `standard` (`standard`, `exclusive`) | `exclusive` attributes each transcript word to its speaker |
| `min-speakers` | integer | no | `1..20` | Known minimum speaker count; set together with `max-speakers` |
| `max-speakers` | integer | no | `1..20` | Known maximum speaker count; set together with `min-speakers` |

## Outputs

- `<name>.json`: `name`, `sample_rate_hz`, `duration_s`, `speakers`,
  `overlap_segments`, `license`, and `segments` (each with `start_s`, `end_s`,
  `speaker`, `overlap`). Exclusive mode adds `words` (each with `word`,
  `start_s`, `end_s`, `speaker`, and `probability` when the sidecar wrote
  one) and `utterances` (consecutive same-speaker words grouped).
- `<name>.rttm`: the same segments as RTTM `SPEAKER` lines.

## Modes

- **Standard mode** writes speaker segments only; a `transcript` input is
  refused. Overlapping speech keeps the model's spans.
- **Exclusive mode** crosses the segments with the `transcript` sidecar:
  each word goes to the speaker whose segment overlaps it most, and a word
  in a silence gap falls back to the nearest segment, so every word is
  attributed (`min_word_attribution = 1.0`).

Example pieces: `examples/diarize.toml` diarizes `examples/two-speaker.wav`;
`examples/cross-whisper.toml` crosses it with
`examples/two-speaker-whisper.json`.

## License

The package code is recorded as MIT (`[[licenses]]` in `package.toml`), with
`imageio-ffmpeg` (BSD-2-Clause), `numpy`, `soundfile` (BSD-3-Clause),
`huggingface-hub` (Apache-2.0), and `pyloudnorm` (MIT) as runtime
dependencies. The model `pyannote/speaker-diarization-community-1` is a
gated repo under CC-BY-4.0: commercial use is allowed, acceptance of its
terms is required, and every JSON asset records
`license = {code = "MIT", model = "pyannote/speaker-diarization-community-1",
model_spdx = "CC-BY-4.0", gated = true}`. See
`skill/references/sources.md`.
