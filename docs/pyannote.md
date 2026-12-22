# pyannote

User-facing notes for the `pyannote` package (`facet = "voice"`,
`pyannote.diarize`, version `0.1.0`): high-accuracy speaker diarization on
CPU with the gated `pyannote/speaker-diarization-community-1` model, with
JSON and RTTM output and an exclusive Whisper/Cohere cross mode.

Requirements: CPU-only (`gpu = false`), `ram_gb = 6`, `disk_gb = 4`, Linux
(`platforms = ["linux"]`), and this package runs alone
(`exclusive = true`). The model repo is gated: accept its terms at
`https://huggingface.co/pyannote/speaker-diarization-community-1` and store
an `hf-token` read token before the first run.

## Inputs

`pyannote.diarize` accepts:

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `audio` | path | yes | — | WAV read directly; other formats decoded with bundled FFmpeg |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Writes `<name>.json` and `<name>.rttm` |
| `transcript` | path | no | — | Whisper or Cohere JSON sidecar; required in exclusive mode, refused in standard mode |
| `mode` | enum | no | `standard` | `exclusive` attributes each transcript word to its speaker |
| `min-speakers` | integer | no | `1..20` | Set together with `max-speakers` |
| `max-speakers` | integer | no | `1..20` | Set together with `min-speakers` |

## Outputs

`<name>.json` holds the source facts, the license record, and one row per
segment: `start_s`, `end_s` (seconds), `speaker` (`SPEAKER_00`,
`SPEAKER_01`, ... in first-seen order), and `overlap` (boolean).
`<name>.rttm` lists the same segments as RTTM `SPEAKER` lines.

In `exclusive` mode the JSON also holds `words` (each with `word`,
`start_s`, `end_s`, `speaker`, and `probability` when the sidecar wrote one)
and `utterances` (consecutive same-speaker words grouped). Each word goes to
the speaker whose segment overlaps it most; a word in a silence gap falls
back to the nearest segment, so attribution is complete
(`min_word_attribution = 1.0`).

## Verification

`verify` checks that the JSON has segments with `SPEAKER_NN` labels in
first-seen order, that each speaker label and boundary lies within `0.15` s
of a fresh diarization of the source, that the license record reads MIT code
plus the gated CC-BY-4.0 model note, and that a `transcript` input is
refused in `standard` mode. In `exclusive` mode it also checks that segments
do not overlap, that every word in the transcript sidecar is attributed to a
declared speaker (`word_attribution = 1.0`), and that `utterances` match
consecutive same-speaker words.

`doctor` checks imports and gated-repo access (`gated_access`, forwarding
`hf-token` when stored and failing if a gated repo has no token) at `quick`
depth and adds a stdlib cross roundtrip at `full` depth.

## License

The package code is recorded as MIT, with `imageio-ffmpeg` (BSD-2-Clause),
`numpy`, `soundfile` (BSD-3-Clause), `huggingface-hub` (Apache-2.0), and
`pyloudnorm` (MIT) as runtime dependencies. The model
`pyannote/speaker-diarization-community-1` is a gated repo under CC-BY-4.0
with required acceptance. See
`packages/pyannote/skill/references/sources.md`.
