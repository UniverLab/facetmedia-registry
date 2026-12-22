---
name: senko
description: Offline speaker diarization on CPU with JSON and RTTM output; mixed speech is one flagged segment, never split, with MIT license record.
---
# senko

`senko.diarize` finds who speaks when in an audio file, offline and on CPU. It
writes `<name>.json` (segments with `start_s`, `end_s`, `speaker`, `overlap`)
and `<name>.rttm` (the same segments as RTTM `SPEAKER` lines), both `license =
"MIT"`. Capability `senko.diarize` lives in the **`voice`** facet.

It is a dependency-light heuristic (energy voice-activity detection plus a
spectral-centroid split), so it needs no model weights and no downloads.

## When to use

- Split a clean recording with **two or more distinct voices** into speaker
  turns before transcription (`whisper.transcribe`) or subtitling.
- Produce **RTTM** for a scoring or annotation tool, from the same run as the
  JSON.
- Get a fast, offline first pass where reproducibility matters more than
  accuracy: the same input always gives the same segments.

## Pieces

Diarize the bundled two-speaker fixture (`examples/diarize.toml`), which holds
a 440 Hz tone for 1 s followed by a 660 Hz tone for 1 s:

```toml
capability = "senko.diarize"

[inputs]
audio = "two-speaker.wav"
name = "two-speaker"
```

Required inputs: `audio` (WAV read directly; other formats decoded by the
bundled FFmpeg) and `name` (`[a-z0-9][a-z0-9-]*`, writing `<name>.json` and
`<name>.rttm`). There are no optional inputs.

## Judging the result

Each segment has `start_s`, `end_s` (seconds, millisecond precision),
`speaker`, and `overlap`. Speakers are `SPEAKER_00`, `SPEAKER_01`, ... in
first-seen order.

`verify` passes when:

- The JSON has at least two segments and at least two speakers.
- Labels run `SPEAKER_00`, `SPEAKER_01`, ... in first-seen order.
- Every boundary is within `0.15` s of a fresh diarization of the source.
- A segment with `overlap = true` carries the label `MIXED`, and a `MIXED`
  label appears only on such a segment.

On the fixture, the expected result is two segments: `0.0`-`1.0` s as
`SPEAKER_00` and `1.0`-`2.0` s as `SPEAKER_01`, both with `overlap = false`.

## Pitfalls

- **No overlap support**: when speakers talk over each other, the mixed speech
  is never split. It is reported as **one segment with `overlap = true`** and
  the label `MIXED`, and no speaker is assigned to it. Do not read a `MIXED`
  span as two people; treat it as "several voices at once".
- **Pitch is the cue**: speakers are told apart by their spectral centroid, so
  voices with similar pitch merge into one speaker, and a single speaker with
  varied pitch can split into two. This is not a neural speaker embedding.
- **Clean input only**: noise and music are voiced frames too, so they can
  appear as speakers. Denoise first with `deepfilter.enhance` if needed.
- **Verify expects two or more speakers**: single-speaker audio passes the
  diarization but fails `verify` by design, because the verifier checks for a
  two-speaker result.
- **Short turns are dropped**: spans under `0.2` s are removed, and silent
  gaps up to `0.1` s bridge two turns by the same speaker.
- **MIT license record**: senko and every runtime dependency are recorded as
  MIT or permissive; see `references/sources.md` for the upstream caveat.
- Full guidance with sources: `references/sources.md`.
