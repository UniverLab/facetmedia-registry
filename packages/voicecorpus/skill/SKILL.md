---
name: voicecorpus
description: Cut clean single-speaker clips from a long recording by voice similarity to a reference clip, with similarity verification and a corpus manifest.
---
# Voicecorpus

`voicecorpus.extract` turns a long recording with several voices into clean
clips of one chosen speaker. It uses the recording, its `whisper.transcribe`
timed transcript, and a 7–30 s reference clip of that person. It separates the
named person by voice similarity; it never identifies anyone.

## When to use

- You have a long recording and a clean reference clip of one speaker, and you
  want 7–30 s clips of that same speaker for a voice profile or dataset.
- The person in the reference clip has agreed to the use of their voice. Do not
  build a corpus from someone who has not agreed.
- You already have a whisper transcript sidecar (`<name>.json`) with timed
  segments. `voicecorpus` does not transcribe audio; run `whisper.transcribe`
  first.
- Not for general diarisation (labelling every speaker) and not for identifying
  unknown people.

## Pieces

The example ships placeholder paths; replace them with your own recording,
transcript, and a clean 7–30 s reference clip of the person who agreed:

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

`name` is the asset base name (`[a-z0-9][a-z0-9-]*`); the run writes
`<name>-001.wav`, `<name>-002.wav`, ... and `<name>.corpus.json`.

Choose a clean reference: 7–30 s of the target speaker, little background
noise, no other voices. A bad reference produces wrong-voice clips or no clips.

The clips feed `voicestudio.profile`: `ref-audio` takes one 7–30 s clip. Pick a
clip with clear speech and no other voice.

## Judging the result

Check the corpus totals and listen to the clips. Wrong-voice clips are found by
listening; lower `threshold` if good speech is missed, raise it or replace the
reference if other voices leak in. `verify` fails a clip that is outside the
duration window, not 24 kHz mono 16-bit PCM WAV, peaks above -1 dBFS, or has
mean similarity below `threshold`. A run with no clips fails with a message
telling you to lower `threshold` or check the reference; a corpus under 60 s
total succeeds with a warning.

## Pitfalls

- A noisy or multi-speaker reference contaminates the selection. Use a clean
  7–30 s reference of only the target speaker.
- `threshold` trades recall for precision: lower keeps more borderline segments,
  higher rejects more possible leaks.
- The transcript drives clip boundaries. Bad whisper timestamps or missing
  segments produce bad cuts.
- `voicecorpus` separates by similarity, not identity. It cannot prove who a
  speaker is; it only selects segments that sound like the reference.
- The package never downloads a model during a run. `facet pull voicecorpus`
  installs the ECAPA model; tests use fixtures and never load SpeechBrain.
