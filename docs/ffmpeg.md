# ffmpeg

User-facing notes for the `ffmpeg` package: how `ffmpeg.convert` snaps a cut to the words of a recording with a `whisper.transcribe` transcript, instead of fixed `start-s`/`end-s` times.

## Snapping a cut to words

A cut made with `start-s` and `end-s` can follow the words of a recording instead of the clock. Set `snap-words` to a `whisper.transcribe` sidecar (`<name>.json`, resolved relative to the piece) and both cut times move to word boundaries before FFmpeg runs, keeping a margin around each word so a render never clips a word in half nor leaves a sliver of silence behind it.

| Input | Type | Bounds / values | Default when omitted |
| --- | --- | --- | --- |
| `snap-words` | path | a `whisper.transcribe` sidecar, `<name>.json` | — (no snapping) |
| `snap-margin-s` | number | 0 to 0.5 | `0.08` |

The sidecar keeps the timed words under `segments[*].words[*]`, each with `start_s` and `end_s`. `snap-margin-s` only takes effect when `snap-words` is set.

## The rule

With `snap-words` set:

- **Start.** Let `w` be the first word whose `end_s` is greater than `start-s`. When `start-s` is greater than `w.start_s - snap-margin-s`, the start becomes `max(0, w.start_s - snap-margin-s)`; otherwise it stays as written.
- **End.** Let `w` be the last word whose `start_s` is less than `end-s`. When `end-s` is less than `w.end_s + snap-margin-s`, the end becomes `w.end_s + snap-margin-s`; otherwise it stays as written.

A time that falls in a silence longer than the margin keeps its value: there is no word to snap to. Applied times are recorded to the millisecond.

## Worked example

`examples/convert-snap.toml` cuts the voice clip with `start-s = 0.62` and `end-s = 0.90` against `examples/voice.words.json`, whose words are "In" 0.06–0.40 s, "this" 0.55–1.05 s and "laboratory" 1.10–1.50 s:

- The start, 0.62 s, sits inside "this", so it moves back to `0.55 - 0.08 = 0.47` s.
- The end, 0.90 s, also sits inside "this", so it moves forward to `1.05 + 0.08 = 1.13` s.

The run keeps 0.47–1.13 s even though the piece asked for 0.62–0.90 s.

```toml
capability = "ffmpeg.convert"

[inputs]
audio = "voice.flac"
name = "voice-words"
format = "wav"
start-s = 0.62
end-s = 0.90
snap-words = "voice.words.json"
snap-margin-s = 0.08
```

## High-passing mix beds

An `ffmpeg.mix` layer whose `role` is `bed` (music beds and sound effects ride as `bed` layers) accepts an optional `highpass-hz`: an integer cutoff from 20 to 200 Hz. When set, the layer is high-passed at that cutoff right after conversion to 48 kHz stereo and before its delay and gain, so sub-bass rumble is cut before it eats the master limiter's headroom. `60` is a good starting point for MOSS sound effects. Voice layers never take it.

The run is refused, before FFmpeg encodes anything, when `highpass-hz` is set on a `voice` layer, when the layer's `role` is missing or is anything but `bed`, or when the value is not an integer from 20 to 200 — a boolean, a float such as `60.0`, a string such as `"60"`, `19` and `201` are all refused with a `ValueError` naming the layer index.

```toml
[[inputs.layer]]
audio = "bed.flac"
role = "bed"
highpass-hz = 60
```

## Refusals

The run is refused, before FFmpeg encodes anything, when:

- `snap-words` names a file that is not a whisper sidecar (it must be an object with a `segments` list);
- the sidecar carries no word timings;
- the snapped cut does not start before it ends;
- `snap-words` is given without `start-s` or `end-s`.

A file that is missing or not JSON is refused the same way, as "not a whisper sidecar".

## Record and preview

The record keeps the cut the piece asked for beside the cut the run applied: `start-s`/`end-s` stay requested, and `applied-start-s`/`applied-end-s` carry the times FFmpeg ran with. The preview's `cut` keeps the same pair under `requested` and `applied`, and the audio viewer shows `requested → applied` when the two differ (a single span when they are equal, and `—` for a side the piece did not cut).

`verify` measures the applied span: the decoded output's duration must be within 20 ms of `applied-end-s − applied-start-s` (or of the applied start to the source's end when only `start-s` is cut).
