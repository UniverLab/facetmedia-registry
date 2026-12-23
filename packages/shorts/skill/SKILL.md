---
name: shorts
description: Narrated vertical 9:16 shorts from a script and media, with burnt-in word captions, a cover frame and a provenance record.
---
# Shorts

`shorts.render` turns a script plus a voice track and visuals — stills,
clips, stock-fetch assets — into a narrated vertical short: a
1080x1920 H.264/AAC MP4 with one burnt-in word caption per word, a
cover JPG and a `.facet.json` provenance record. Rendered on CPU with
the static FFmpeg binary bundled by `imageio-ffmpeg` (`libx264`,
`yuv420p`, `aac`, `+faststart`). No models, no GPU.

## When to use

- When a **script needs a narrated vertical short** for a feed: pass
  `script` (plain text) with `media` (images or clips, stock-fetch
  assets allowed), plus `narration` (a voice track built by
  `voicestudio` or `kokoro` whose duration sets the short's length).
- When **each line needs its own visual**: pass `segments` (a list of
  `{text, media}`) instead of `script` with `media`, never both — each
  segment keeps its visual over a word-count time slice.
- When **media is still proxy-only**: pass the `stock.proxy` files as
  `media` while cutting — only the final render resolves each proxy to
  its heavy file through the proxy ficha, failing when the heavy is
  missing or its origin differs.
- When the short needs a **music bed**: pass `music` (looped under the
  narration) and set `duck-db` (default `-12`, the bed drops that far
  in dB while the narration sounds, same scale as `ffmpeg.mix`).
- It **does not transcribe or synthesize speech**: `narration` is an
  input path, and caption timings are an even spread across it, never
  measured words — run `whisper` first when measured timings matter.
- It **does not post anything**: publishing packages own that.

## Pieces

```toml
capability = "shorts.render"

[inputs]
script = "hello bright world"
narration = "voice.wav"
media = ["still-a.png"]
name = "hello-short"
```

`script` is the narration text, at most 2000 characters
(`MAX_SCRIPT_CHARS`); longer scripts are refused with
`E_SHORT_TOO_LONG`. `segments` is the alternative: one `{text, media}`
entry per line, with the same 2000-character total. Either `script`
with `media` or `segments`, never both. `narration` is the voice track,
resolved relative to the piece file. `name` is the asset base name
(`[a-z0-9][a-z0-9-]*`); the runner writes `<name>.mp4` (1080x1920 at
30 fps), `<name>.jpg` (cover frame), `<name>.srt` (one cue per word),
`<name>.words.json` (whisper-shaped sidecar) and `<name>.facet.json`
(hashes of script, voice, media and music, plus the tool version).

## Judging the result

- The MP4 is non-empty, its pixels are exactly 1080x1920, its duration
  matches the narration within 0.2 s, and it carries an audio stream.
- Captions sit inside platform-chrome safe margins (fontsize 48,
  margin-v 320) and their cues match the `.words.json` timings.
- The cover JPG and the `.facet.json` record sit beside the MP4, and
  the record's tool version and sha256 match the render.
- Every asset ships a `video`-kind preview (`<name>.mp4.preview.json`)
  with probed width, height, frame count and fps; `prompt` is
  `render video <name>` and `seed` is 0.
- `doctor` checks the FFmpeg binary plus the NumPy, soundfile and
  Pillow imports at `quick` depth, and renders plus verifies a 2 s
  synthetic short in a temp dir at `full` depth.

## Pitfalls

- A **script past 2000 characters** is refused before any frame
  renders — shorten the script or split it across pieces.
- **Caption timings are evenly spread**, not transcribed: fast and slow
  passages get equal time per word.
- A **very short narration** leaves captions little room: one cue per
  word at 30 fps needs a narration long enough to read.
- `segments` entries resolve `media` relative to the piece file like
  `narration` does; a missing path fails the piece before rendering.
- Still images hold their frame for the whole slice: a short of only
  stills is a slideshow, which is the point — verify still passes it.
