# qwen3tts

User-facing notes for the `qwen3tts` package (`facet = "voice"`,
`qwen3tts.speak`, version `0.1.0`): Spanish-first narration with
Qwen3-TTS stock voices or consented zero-shot cloning, checked by
transcription. It complements `kokoro.speak`: pick it when the
narration should carry Spanish natively, with English second, or when
a clip needs an emotional direction or a specific person's cloned
voice.

Stock speakers come from the CustomVoice checkpoint (`Serena`,
`Vivian`, `Ryan`, `Aiden`, `Uncle_Fu`, `Ono_Anna`, `Sohee`, `Eric`,
`Dylan`; default `Serena`); every speaker narrates Spanish and
English. Cloning loads the Base checkpoint instead, from a
three-second `ref-audio` sample plus its `ref-text` transcript, and
only with `consent = true` from the voice's owner. The checkpoints
are Apache-2.0.

The package runs with `gpu = false` (`ram_gb = 8`, `disk_gb = 12`,
`exclusive = true`); the first `facet pull qwen3tts` downloads
several gigabytes (the checkpoints of the chosen size plus the
486 MB whisper model), and later runs are offline.

## Inputs

`qwen3tts.speak` accepts:

| Input | Type | Bounds / values | Default when omitted |
| --- | --- | --- | --- |
| `voice` | enum | the 9 stock speakers | `Serena` |
| `language` | enum | `es`, `en` | `es` |
| `model-size` | enum | `0.6B` (about 1.8 GB VRAM, fast), `1.7B` (higher quality, slower) | `0.6B` |
| `speed` | number | 0.5 to 2.0 | `1.0` |
| `target-lufs` | number | −30 to −10, capped so the peak stays at or below −1.0 dBFS | `-16.0` |
| `cache` | boolean | `true` or `false` | `true` (reuse a verified cached clip) |
| `ref-audio` | path | the cloning sample, relative to the piece | — (stock voice when absent) |
| `ref-text` | string | the sample's exact transcript | — (required for cloning) |
| `consent` | boolean | the owner's explicit yes to cloning | `false` |
| `instruct` | string | free-text delivery direction; wins over `emotion` | — |
| `emotion` | enum | `neutral`, `happy`, `sad`, `angry`, `surprised`, `fearful` | `neutral` |
| `clip` | array | one or more clips; each writes `<name>.wav` at 24 kHz | — (required) |

Each clip takes `name` and `text` (both required) and may override
the piece `voice` and `speed` per clip.

Example piece fragment (Spanish, `examples/es.toml`):

```toml
capability = "qwen3tts.speak"

[inputs]
voice = "Serena"
language = "es"

[[inputs.clip]]
name = "bienvenida"
text = "Bienvenidos al laboratorio. Hoy probamos una voz nueva en español, clara y cercana."
```

## Cloning consent

A voice may be cloned only from a sample its owner supplied for that
purpose. The run refuses a clip that names `ref-audio` without
`consent = true` or without `ref-text`, naming what is missing, and
writes no WAV. Every cloned clip writes `<name>.receipt.json` beside
the WAV with the `profile`, the `ref_text`, the `source` sample and
the `consent` flag, so the record shows whose voice this was and
where it came from.

## Verification and previews

`verify` transcribes each clip with faster-whisper `small` and passes
it while the word error rate stays at or under `wer_max = 0.05`, its
peak sits above −40 dBFS, and it holds no run of digital silence
longer than 200 ms between its first and last non-silent sample.
`preview` writes an `audio` preview (`<clip>.wav.preview.json`) with
the loudness, the transcript, the word error rate and the
word-by-word alignment. `facet check <clip>.wav` re-verifies a clip
already on disk. Identical synthesis attempts reuse a verified clip
from the package clip cache instead of synthesizing again; set
`cache` to `false` to bypass it.

## Bundled examples

- `packages/qwen3tts/examples/es.toml` — copy with
  `facet example qwen3tts.speak` (Spanish).
- `packages/qwen3tts/examples/en.toml` — the English companion.
