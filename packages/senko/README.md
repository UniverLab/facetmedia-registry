# senko — offline speaker diarization

User-facing notes for the `senko` package (`facet = "voice"`,
`senko.diarize`, version `0.1.0`): ultrafast offline speaker diarization on
CPU, with JSON and RTTM output.

Requirements: CPU-only (`gpu = false`), `ram_gb = 4`, `disk_gb = 2`, Linux
(`platforms = ["linux"]`). No model weights and no downloads.

## Inputs

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `audio` | path | yes | — | WAV read directly; other formats decoded with bundled `imageio-ffmpeg` |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Writes `<name>.json` and `<name>.rttm` |

## Outputs

- `<name>.json`: `name`, `sample_rate_hz`, `duration_s`, `speakers`,
  `overlap_segments`, `license`, and `segments` (each with `start_s`, `end_s`,
  `speaker`, `overlap`).
- `<name>.rttm`: the same segments as RTTM `SPEAKER` lines.

## Limits

- **No overlap support.** Mixed speech is one segment with `overlap = true` and
  the label `MIXED`; it is never split into speakers.
- Speakers are told apart by spectral centroid (a heuristic), not a neural
  speaker embedding.

Example piece: `examples/diarize.toml` diarizes `examples/two-speaker.wav`.

## License

`senko` is recorded as MIT (`[[licenses]]` in `package.toml`), with
`imageio-ffmpeg` (BSD-2-Clause), `numpy`, `soundfile`, and `pyloudnorm`
(BSD-3-Clause and MIT) as runtime dependencies. See `skill/references/sources.md`.
