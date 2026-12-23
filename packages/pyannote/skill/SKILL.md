---
name: pyannote
description: High-accuracy speaker diarization on CPU with a gated pyannote model and an exclusive Whisper/Cohere cross mode, JSON and RTTM output, MIT code with gated model record.
---
# pyannote

`pyannote.diarize` finds who speaks when in an audio file, on CPU, with the
gated `pyannote/speaker-diarization-community-1` model. It writes
`<name>.json` (segments with `start_s`, `end_s`, `speaker`, `overlap`) and
`<name>.rttm` (the same segments as RTTM `SPEAKER` lines). Capability
`pyannote.diarize` lives in the **`voice`** facet (audio work in its
description).

It is the precision alternative to `senko.diarize`: neural speaker
embeddings instead of a pitch heuristic, suited to noisy recordings and
similar voices — at the price of a gated download and heavier requirements
(`ram_gb = 6`, `disk_gb = 4`, `exclusive = true`).

## When to use

- Split a recording with **two or more voices** into speaker turns before
  transcription (`whisper.transcribe`) or subtitling, where accuracy matters
  more than speed.
- Produce **word-level speaker attribution**: run in `exclusive` mode with a
  Whisper or Cohere Transcribe JSON sidecar to learn which speaker said each
  word.
- Produce **RTTM** for a scoring or annotation tool, from the same run as the
  JSON.
- Check gated access first: `doctor` reports whether the gated repo answers
  before any run, so a missing acceptance fails fast instead of mid-run.

## Pieces

Diarize the bundled two-speaker fixture (`examples/diarize.toml`), which holds
a 440 Hz tone for 1 s followed by a 660 Hz tone for 1 s:

```toml
capability = "pyannote.diarize"

[inputs]
audio = "two-speaker.wav"
name = "two-speaker"
```

Required inputs: `audio` (WAV read directly; other formats decoded by the
bundled FFmpeg) and `name` (`[a-z0-9][a-z0-9-]*`, writing `<name>.json` and
`<name>.rttm`). Optional inputs: `transcript` (a Whisper or Cohere JSON
sidecar with timed words), `mode` (`standard` by default, `exclusive` for
the cross), and `min-speakers` / `max-speakers` (`1..20`, set together).

Cross the fixture with Whisper timings (`examples/cross-whisper.toml`):

```toml
capability = "pyannote.diarize"

[inputs]
audio = "two-speaker.wav"
name = "two-speaker-cross"
transcript = "two-speaker-whisper.json"
mode = "exclusive"
```

## Judging the result

Each segment has `start_s`, `end_s` (seconds, millisecond precision),
`speaker`, and `overlap`. Speakers are `SPEAKER_00`, `SPEAKER_01`, ... in
first-seen order.

`verify` passes when:

- The JSON has at least one segment with `SPEAKER_NN` labels in first-seen
  order.
- Each boundary lies within `0.15` s of a fresh diarization of the source.
- The license record reads `code = "MIT"`,
  `model = "pyannote/speaker-diarization-community-1"`,
  `model_spdx = "CC-BY-4.0"`, `gated = true`.
- In `exclusive` mode, every word carries a speaker
  (`min_word_attribution = 1.0`) and `utterances` group consecutive
  same-speaker words; a `transcript` input in `standard` mode fails.

On the fixture, the expected result is two segments: `0.0`-`1.0` s as
`SPEAKER_00` and `1.0`-`2.0` s as `SPEAKER_01`; in `exclusive` mode the
first two words go to `SPEAKER_00` and the last two to `SPEAKER_01`.

## Pitfalls

- **Gated model**: the repo `pyannote/speaker-diarization-community-1` needs
  its terms accepted and, for downloads, a stored `hf-token` read token
  (`https://huggingface.co/settings/tokens`). Run `doctor` first: its
  `gated_access` check reports the access status before any run.
- **Transcript is exclusive-only**: passing `transcript` in `standard` mode
  is refused, and `exclusive` mode without one fails. Match the mode to the
  inputs.
- **Overlaps are clipped in exclusive mode**: every instant belongs to
  exactly one speaker so words attribute cleanly; `standard` mode keeps the
  model's spans.
- **Words fall back to the nearest segment in gaps**: a word in a silence gap
  takes the closest speaker rather than going unattributed, so attribution
  stays complete (`1.0`).
- **MIT code, gated model**: the package code is MIT but the model repo is
  CC-BY-4.0 with required acceptance; every JSON asset records both. See
  `references/sources.md`.
- Full guidance with sources: `references/sources.md`.
