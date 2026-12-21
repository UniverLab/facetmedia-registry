# shorts

User-facing notes for the `shorts` package: how `shorts.render` turns a script and a voice track into a narrated vertical short with burnt-in word captions.

## Two shapes of piece

A plain-text script with shared visuals, or per-segment visuals — never both:

```toml
capability = "shorts.render"

[inputs]
script = "hello bright world"
narration = "voice.wav"
media = ["still-a.png"]
name = "hello-short"
```

```toml
capability = "shorts.render"

[[inputs.segments]]
text = "hello bright world of vertical shorts"
media = "still-a.png"

[[inputs.segments]]
text = "each line keeps its own visual"
media = "still-b.png"

[inputs]
narration = "voice.wav"
name = "hello-short"
```

| Input | Type | Bounds / values | Default when omitted |
| --- | --- | --- | --- |
| `script` | string | at most 2000 chars (`E_SHORT_TOO_LONG` past it) | — (use `segments`) |
| `segments` | array | one `{text, media}` per line, same 2000-char total | — (use `script` + `media`) |
| `narration` | path | a voicestudio/kokoro voice track; its duration is the short's length | required |
| `media` | array | images or clips, stock-fetch assets allowed | — (required with `script`) |
| `music` | path | looped under the narration | — (no bed) |
| `duck-db` | number | -30 to 0 | `-12` |
| `name` | string | `^[a-z0-9][a-z0-9-]*$` | required |

## What the run writes

Every visual is reframed to 1080x1920 by center crop (the video-ops crop mode), concatenated to the narration's length, and mixed under an optional music bed ducked by `duck-db` with a sidechain compressor. Captions are one cue per word, burnt in with libass at fontsize 48 and margin-v 320 so platform chrome never covers them. Beside `<name>.mp4` the run writes `<name>.jpg` (cover frame), `<name>.srt` (the word cues), `<name>.words.json` (whisper-shaped timed words) and `<name>.facet.json` (sha256 of the MP4 plus hashes of the script, voice, media and music, with the tool name and version).

Caption timings are an even spread across the narration, never a transcription: fast and slow passages get equal time per word. For measured timings, transcribe with `whisper` or `cohere-transcribe` first — the `.words.json` sidecar uses the whisper segment shape, which `cohere-transcribe.transcribe` also writes, so the two compare directly.

Media may be `stock.proxy` files: cut with the lightweight proxy while its ficha (origin and license of the heavy file) travels beside it, and only the final render resolves each proxy to its heavy file. The render fails when the heavy is missing or its origin (`provider`, `remote_id`) differs from the registered download — the comparison is of origin, never of bytes, because the proxy is lightweight by definition. `verify` propagates those fichas into its metrics.
