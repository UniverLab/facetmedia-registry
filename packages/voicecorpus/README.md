# voicecorpus

`facet run voicecorpus.extract` cuts clean single-speaker clips from a long
recording. It takes the recording, the timed transcript `whisper.transcribe`
writes, and a short reference clip of the person you want. It keeps the
transcript segments whose voice sounds like the reference, joins nearby
segments, and writes 24 kHz mono 16-bit PCM WAV clips plus a corpus manifest.

It belongs to the **`voice`** facet and writes `audio` clips and a `text`
corpus manifest.

## Piece fields

`voicecorpus.extract`:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `audio` | path | yes | — | long recording |
| `transcript` | path | yes | — | `<name>.json` whisper sidecar with timed segments |
| `reference` | path | yes | — | clean 7–30 s clip of the target speaker |
| `name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; writes `<name>-NNN.wav` and `<name>.corpus.json` |
| `threshold` | number | no | `0.55` | 0.3..0.9; minimum cosine similarity to the reference |
| `min-seconds` | number | no | `7` | 7..30; clips shorter than this are dropped |
| `max-seconds` | number | no | `30` | 7..30; runs longer than this are cut at the last segment boundary that fits |

`min-seconds` above `max-seconds` is refused as `invalid_input`.

## Behaviour

The runner resamples audio to 16 kHz mono for embedding and uses SpeechBrain's
ECAPA-TDNN speaker encoder (`ecapa-voxceleb`) offline from the pulled model. It
embeds the reference and every transcript segment of at least 1 s. Segments with
cosine similarity at or above `threshold` are kept. Consecutive kept segments
whose gap is at most 0.6 s are joined. A run longer than `max-seconds` is cut at
the last segment boundary that fits. Runs shorter than `min-seconds` are
dropped.

Each output clip is cut from the original audio, converted to 24 kHz mono 16-bit
PCM WAV, given a 10 ms fade at both ends, and peak-normalised to -3 dBFS.

## Outputs

The run writes `<name>-001.wav`, `<name>-002.wav`, ... and `<name>.corpus.json`.
The corpus JSON lists, for each clip, its file, `start`, `end`, `seconds`, mean
`similarity`, and the transcript text of its segments, plus totals, kept/dropped
segment counts, and warnings.

A run that finds no clip fails with a message telling the person to lower
`threshold` or check the reference. A corpus under 60 s total succeeds with a
warning that it is little for a voice profile.

## Verification

`verify` re-reads every clip and fails, naming the clip, when it is outside
`min-seconds` and `max-seconds`, is not 24 kHz mono, peaks above -1 dBFS, or has
mean similarity to the reference under `threshold`.

## Preview

The preview shows totals and the table of clips. The receipt records the model
id, the threshold, and the counts of segments kept and dropped.

## Licences and model

SpeechBrain and the ECAPA-TDNN VoxCeleb model are Apache-2.0. The model is
pinned to `speechbrain/spkrec-ecapa-voxceleb` at revision
`0f99f2d0ebe89ac095bcc5903c4dd8f72b367286`, `bytes = 89127503`, the sum of every
file at that revision except `.gitattributes` and `README.md`.

## Machine cost

No GPU, 4 GB RAM, 3 GB disk, `exclusive = true`, Linux only. The first pull
downloads the model; later runs are offline. Tests use fixtures and do not load
SpeechBrain or download a model.

## Bundled examples

- `voicecorpus.extract` — `examples/extract.toml`: replace the audio,
  transcript, and reference with your own recording and a 7–30 s clean reference
  clip of the person who agreed to the use of their voice.
