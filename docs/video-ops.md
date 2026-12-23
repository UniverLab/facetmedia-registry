# video-ops

User-facing notes for the `video-ops` package: how `video-ops.transcode` snaps its trim to the words of a recording with a `whisper.transcribe` or `cohere-transcribe.transcribe` transcript, instead of fixed `start-s`/`end-s` times; and how `video-ops.highlights` cuts a long recording into top-N highlight clips cited to that transcript.

## Snapping a trim to words

A trim made with `start-s` and `end-s` can follow the words of a recording instead of the clock. Set `snap-words` to a `whisper.transcribe` or `cohere-transcribe.transcribe` sidecar (`<name>.json`, resolved relative to the piece) and both trim times move to word boundaries before FFmpeg runs, keeping a margin around each word so a render never clips a word in half nor leaves a sliver of silence behind it.

| Input | Type | Bounds / values | Default when omitted |
| --- | --- | --- | --- |
| `snap-words` | path | a `whisper.transcribe` or `cohere-transcribe.transcribe` sidecar, `<name>.json` | — (no snapping) |
| `snap-margin-s` | number | 0 to 0.5 | `0.08` |

The sidecar keeps the timed words under `segments[*].words[*]`, each with `start_s` and `end_s`. `snap-margin-s` only takes effect when `snap-words` is set.

## The rule

With `snap-words` set:

- **Start.** Let `w` be the first word whose `end_s` is greater than `start-s`. When `start-s` is greater than `w.start_s - snap-margin-s`, the start becomes `max(0, w.start_s - snap-margin-s)`; otherwise it stays as written.
- **End.** Let `w` be the last word whose `start_s` is less than `end-s`. When `end-s` is less than `w.end_s + snap-margin-s`, the end becomes `w.end_s + snap-margin-s`; otherwise it stays as written.

A time that falls in a silence longer than the margin keeps its value: there is no word to snap to. Applied times are recorded to the millisecond.

## Worked example

`examples/transcode-words.toml` trims `fixture.mp4` with `start-s = 0.20` and `end-s = 0.70` against `examples/fixture.words.json`, whose words are "the" 0.10–0.30 s and "central" 0.60–0.85 s:

- The start, 0.20 s, sits inside "the", so it moves back to `0.10 - 0.08 = 0.02` s.
- The end, 0.70 s, sits inside "central", so it moves forward to `0.85 + 0.08 = 0.93` s.

The run keeps 0.02–0.93 s even though the piece asked for 0.20–0.70 s.

```toml
capability = "video-ops.transcode"

[inputs]
video = "fixture.mp4"
name = "fixture-words"
crf = 24
start-s = 0.20
end-s = 0.70
snap-words = "fixture.words.json"
snap-margin-s = 0.08
```

## Refusals

The run is refused, before FFmpeg encodes anything, when:

- `snap-words` names a file that is not a whisper sidecar (it must be an object with a `segments` list);
- the sidecar carries no word timings;
- the snapped cut does not start before it ends;
- `snap-words` is given without `start-s` or `end-s`.

A file that is missing or not JSON is refused the same way, as "not a whisper sidecar".

## Record and preview

The record keeps the trim the piece asked for beside the trim the run applied: `start-s`/`end-s` stay requested, and `applied-start-s`/`applied-end-s` carry the times FFmpeg ran with. The preview's `cut` keeps the same pair under `requested` and `applied`, and the video viewer shows `requested → applied` when the two differ (a single span when they are equal, and `—` for a side the piece did not trim).

`verify` probes the output for non-zero bytes, a positive duration, and positive width and height; the record and preview are where the requested and applied trim are read.

## Highlights from a transcript

`video-ops.highlights` cuts a long recording into `count` highlight clips. Every transcript segment is scored by word density, the top-`count` non-overlapping segments win, and each window is clamped or expanded to [`min-duration-s`, `max-duration-s`] around its center, re-snapped outward to word boundaries, and kept inside the transcript's first word start to last word end. Each clip renders with the same `transcode_args` H.264/AAC settings as `transcode`, named `<name>-h1.mp4`, `<name>-h2.mp4`, and so on, with a `<name>.highlights.json` sidecar carrying each clip's cited title, start, end, and score.

| Input | Type | Bounds / values | Default when omitted |
| --- | --- | --- | --- |
| `video` | path | a video the bundled FFmpeg decodes | — (required) |
| `transcript` | path | a `whisper.transcribe` or `cohere-transcribe.transcribe` sidecar, `<name>.json` | — (required) |
| `count` | integer | 1 to 10 | `3` |
| `min-duration-s` | number | at least 0 | `15.0` |
| `max-duration-s` | number | at least 0 | `60.0` |
| `name` | string | `^[a-z0-9][a-z0-9-]*$` | — (required) |
| `crf` | integer | 14 to 38 | `23` |

The scoring rule is `score = round(words / duration_s, 3)` per segment, densest first with ties broken by earlier start. A clip title is the winning segment's first seven words. No cut invents a range outside the transcript: the words mandate every timestamp.

## Highlights worked example

`examples/highlights.toml` cuts three clips from `examples/highlights.words.json` with `count = 3`, `min-duration-s = 15.0`, and `max-duration-s = 60.0`:

- "breaking news today markets rally hard on" scores 12 words / 4 s = 3.0; its 45.00–49.00 s segment expands around its center to the 15 s minimum, 39.50–54.50 s, both ends resting in silence.
- "the quick brown fox jumps over the" scores 20 words / 10 s = 2.0; its 20.00–30.00 s segment expands to 17.50–32.50 s.
- "thanks for watching remember to subscribe and" scores 18 words / 10 s = 1.8; its 120.00–130.00 s segment expands to the transcript end, 114.00–129.00 s.

With `max-duration-s = 2.0` the winning segment instead shrinks around its center, 46.00–48.00 s, re-snaps outward to the enclosing words, 45.80–48.12 s, and caps back to the last word end that fits, 45.80–47.52 s.

## Highlights refusals

The run is refused, before FFmpeg encodes anything, when:

- `transcript` is missing, so there is nothing to cite (`highlights: no transcript`);
- `transcript` is not a whisper sidecar or carries no word timings;
- `min-duration-s` exceeds `max-duration-s`;
- `count` is less than 1.

`verify` checks each clip like a `transcode` output (non-zero bytes, positive duration and dimensions); the preview is one video entry per clip.
