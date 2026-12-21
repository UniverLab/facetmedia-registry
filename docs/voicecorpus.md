# voicecorpus

User-facing notes for the `voicecorpus` package: `voicecorpus.extract` cuts clean clips of one chosen speaker out of a long recording with several voices, using the recording, its timed transcript (a `<name>.json` sidecar from `whisper.transcribe` or `cohere-transcribe.transcribe`), and a reference clip of that person. It separates the named person by voice similarity; it never identifies anyone. The person in the reference clip must have agreed to the use of their voice.

## Inputs

| Input | Type | Bounds / values | Default when omitted |
| --- | --- | --- | --- |
| `audio` | path | the long recording | — (required) |
| `transcript` | path | the `<name>.json` sidecar `whisper.transcribe` or `cohere-transcribe.transcribe` writes, with the timed segments | — (required) |
| `reference` | path | a clean clip of the target speaker, 7 to 30 s | — (required) |
| `name` | string | `^[a-z0-9][a-z0-9-]*$` | — (required) |
| `threshold` | number | 0.3 to 0.9 | `0.55` |
| `min-seconds` | number | 7 to 30 | `7` |
| `max-seconds` | number | 7 to 30 | `30` |

`threshold` is the minimum cosine similarity of a segment's voice embedding to the reference's. A piece whose `min-seconds` is above its `max-seconds` is refused as `invalid_input`. A reference outside 7–30 s of speech is refused: pick 7–30 s of the target speaker with little background noise and no other voices. A bad reference produces wrong-voice clips or no clips.

Example piece fragment (replace the paths with your own recording, transcript, and the reference of the person who agreed):

```toml
capability = "voicecorpus.extract"

[inputs]
audio = "recording.wav"
transcript = "recording.json"
reference = "speaker-ref.wav"
name = "speaker"
threshold = 0.55
min-seconds = 7
max-seconds = 30
```

## How clips are chosen and cut

Audio is resampled to 16 kHz mono for embedding. Every transcript segment of at least 1 s is embedded and kept when its similarity to the reference is at least `threshold`. Consecutive kept segments whose gap is at most 0.6 s join into one run; a run longer than `max-seconds` is cut at the last segment boundary that fits; runs shorter than `min-seconds` are dropped.

Each run is cut from the original audio and rendered to 24 kHz mono 16-bit PCM WAV with a 10 ms fade at both ends, peak-normalised to -3 dBFS.

## Outputs

The run writes `<name>-001.wav`, `<name>-002.wav`, and so on, plus `<name>.corpus.json`, which lists for each clip its file, `start`, `end`, `seconds`, mean `similarity`, and the transcript text of its segments, together with the totals (`total_clips`, `total_seconds`, `segments_kept`, `segments_dropped`, `threshold`).

A run that finds no clip fails with a message telling you to lower `threshold` or check the reference. A corpus under 60 s in total succeeds with a warning that it is little for a voice profile.

## Record and preview

The preview shows the totals and the table of clips. The receipt records the model id (`ecapa-voxceleb`), the `threshold`, and the counts of segments kept and dropped.

`verify` re-reads every clip and fails, naming the clip, when it is outside `min-seconds` and `max-seconds`, is not 24 kHz mono, peaks above -1 dBFS, or has a mean similarity to the reference under `threshold`.

## Feeding a voice profile

The clips feed `voicestudio.profile`: `ref-audio` takes one 7–30 s clip. Pick a clip with clear speech and no other voice. Wrong-voice clips are found by listening: lower `threshold` if good speech is missed, raise it or replace the reference if other voices leak in.
