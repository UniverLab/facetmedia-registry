# shorts

Narrated vertical shorts (1080x1920 MP4, H.264/AAC) from a script and
media: each visual is reframed to the vertical canvas by center crop,
concatenated to the narration's length, mixed under an optional music
bed ducked by a sidechain compressor, captioned with one burnt-in word
cue per word, and shipped with a cover frame plus a `.facet.json`
provenance record. It belongs to the **`video`** facet and writes
`video` assets. Light package: **no models, no GPU, not exclusive.**

Word timings are an even spread across the narration, never a
transcription: the runner stays offline at render time. For measured
word timings, run `whisper` first — the `.words.json` sidecar the
runner writes uses the whisper segment shape, so the two compare.

## Piece fields

`shorts.render` — render a narrated vertical short from a script:

| Field | Type | Required | Default | Notes |
|---|---|---|---|---|
| `script` | string | — | — | plain-text narration, at most 2000 chars; either this with `media`, or `segments` |
| `segments` | array | — | — | `[{text, media}]` per-segment narration with its own visual; either this, or `script` with `media` |
| `narration` | path | yes | — | voice track built by voicestudio or kokoro; its duration sets the short's length |
| `media` | array | — | — | visuals for a plain-text script, incl. stock-fetch assets and stock proxies; equal-duration slices |
| `music` | path | — | — | optional music bed, looped under the narration and ducked by `duck-db` |
| `duck-db` | number | — | `-12` | -30–0 dB the bed drops while the narration sounds |
| `name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; writes `<name>.mp4`, `.jpg`, `.srt`, `.words.json`, `.facet.json` |

A script past 2000 characters is refused with `E_SHORT_TOO_LONG`.

## Verification and doctor

`verify` checks the MP4 is non-zero, its pixels are exactly
1080x1920, its duration matches the narration within 0.2 s, it carries
an audio stream, and the `<name>.jpg` cover plus the `<name>.facet.json`
record sit beside it with the record's tool version and sha256 matching
the render. Media may be stock proxies: editing cuts with the
lightweight file, and only the render resolves each proxy to the heavy
file its ficha names, failing when the heavy is missing or its origin
(`provider`, `remote_id`) differs — origin, never bytes. `verify`
propagates the stock fichas beside the media into its metrics and
fails a proxy whose heavy would not resolve. `preview` writes the video schema's fields per asset
(`prompt` is `render video <name>`, `seed` is 0). `doctor` checks the
FFmpeg binary plus the NumPy, soundfile and Pillow imports at `quick`
depth, and renders plus verifies a 2 s synthetic short in a temp dir
at `full` depth.

## Licences

| Subject | SPDX |
|---|---|
| imageio-ffmpeg | BSD-2-Clause |
| FFmpeg | GPL-3.0-or-later |
| numpy | BSD-3-Clause |
| soundfile | BSD-3-Clause |
| pillow | MIT-CMU |

## Bundled examples

- `examples/render.toml` — a two-segment vertical short from the
  bundled narration and stills (`voice.wav`, `still-a.png`,
  `still-b.png`).
