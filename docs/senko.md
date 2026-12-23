# senko

User-facing notes for the `senko` package (`facet = "voice"`, `senko.diarize`,
version `0.1.0`): ultrafast offline speaker diarization on CPU, with JSON and
RTTM output and no speaker-overlap support.

Requirements: CPU-only (`gpu = false`), `ram_gb = 4`, `disk_gb = 2`, Linux
(`platforms = ["linux"]`). No model weights and no downloads.

## Inputs

`senko.diarize` accepts:

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `audio` | path | yes | — | WAV read directly; other formats decoded with bundled FFmpeg |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Writes `<name>.json` and `<name>.rttm` |

## Outputs

`<name>.json` holds the source facts and one row per segment:
`start_s`, `end_s` (seconds), `speaker` (`SPEAKER_00`, `SPEAKER_01`, ... in
first-seen order, or `MIXED`), and `overlap` (boolean). `<name>.rttm` lists the
same segments as RTTM `SPEAKER` lines.

## Speaker overlap

Overlapping speech is **not** split. A span where two voices sound at once is
one segment with `overlap = true` and the label `MIXED`, and no speaker is
assigned to it.

## Verification

`verify` checks that the JSON has at least two speakers in first-seen
`SPEAKER_NN` order, that `MIXED` appears only on overlap segments, and that each
boundary lies within `0.15` s of a fresh diarization of the source.

`doctor` checks imports at `quick` depth and diarizes a 1 s synthetic tone at
`full` depth.

## License

`senko` is recorded as MIT, with `imageio-ffmpeg` (BSD-2-Clause), `numpy`,
`soundfile`, and `pyloudnorm` (BSD-3-Clause and MIT) as runtime dependencies.
See `packages/senko/skill/references/sources.md`.
