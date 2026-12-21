# byok-tts

User-facing notes for the `byok-tts` package: `byok-tts.speak` narrates
text with a paid ElevenLabs voice on your own API key. Local voices
stay the default everywhere; this package is explicit per call, never a
silent fallback.

## Inputs

| Input | Type | Bounds / values | Default when omitted |
| --- | --- | --- | --- |
| `text` | string | the passage to narrate | — (required) |
| `voice-id` | string | the ElevenLabs voice id | — (required) |
| `model` | enum | `eleven_multilingual_v2` | `eleven_multilingual_v2` |

Example piece fragment:

```toml
capability = "byok-tts.speak"

[inputs]
text = "En este laboratorio probamos una voz generada para el catálogo."
voice-id = "pNInz6obpgDQGcFmaJgB"
model = "eleven_multilingual_v2"
```

## Cost

The adapter declares its estimates in USD and the dry run quotes them
from the text length alone, with no credentials:
`eleven_multilingual_v2` bills $0.30 per 1,000 characters, rounded up,
so the estimate is `ceil(chars / 1000) × $0.30`. The vendor bills your
key; facet never sees the charge.

## Authentication

The agent never handles a secret. Connect with `facet auth login
byok-tts`, which stores `byok-tts-api-key`; confirm with `facet doctor
speak --full`.

## Outputs

A real run saves `speak.mp3` beside the piece and answers the receipt's
`audio` object: provider, model, state `generated`, the file, and the
cost the dry run quoted. `verify` checks the file exists and the model
and cost match the inputs; `preview` writes the preview with the file,
the model and the cost estimate. The key appears in none of them.
