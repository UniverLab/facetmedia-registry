# byok-tts

User-facing notes for the `byok-tts` package (`facet = "voice"`,
provider `ElevenLabs`, version `0.1.0`): `byok-tts.speak` narrates text
with a paid ElevenLabs voice on your own API key. Local voices stay the
default everywhere — this package never replaces `kokoro.speak` and is
explicit per call, never a silent fallback.

The adapter uses Python 3.12 stdlib HTTPS only (no vendor SDK),
licensed **MIT**, targeting Linux (`gpu = false`, `ram_gb = 1`,
`disk_gb = 0.2`, `exclusive = false`). Vendor documentation and data
retention links are recorded in
`packages/byok-tts/skill/references/sources.md`.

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

## Cost and dry run

The adapter declares its estimates in USD and `facet run <piece>
--dry-run` quotes them from the text length alone, with no credentials
and no network call: `eleven_multilingual_v2` bills $0.30 per 1,000
characters, rounded up, so the estimate is
`round(ceil(chars / 1000) × 0.30, 4)`. The vendor bills your key; facet
never sees the charge.

The dry run returns an `audios` entry with `chars`, `voice`, `model`,
`account = "(not set)"`, and `cost` (`model`, `units`, `unit`,
`amount`, `currency`), plus group `warnings` naming the missing secret
fix when `FACET_SECRET_BYOK_TTS_API_KEY` is not set, noting that local
voices stay the default, and confirming no network call or key read
occurred.

## Authentication and diagnostics

The agent never handles a secret. Connect interactively with
`facet auth login byok-tts`, which stores `byok-tts-api-key` (or in a
non-interactive shell, run `facet secret set byok-tts byok-tts-api-key`
yourself in your own terminal).

The key is read via `secret("byok-tts-api-key")` only in `run` and
`doctor --full`, and travels only in the HTTPS `Authorization: Bearer`
header to `https://api.elevenlabs.io/v1/text-to-speech/{voice_id}` (and
`https://api.elevenlabs.io/v1/user` during `doctor --full`). Missing
keys fail closed and name `facet auth login byok-tts`.

Check setup with `facet doctor speak` (`quick` depth checks `imports`
and whether `FACET_SECRET_BYOK_TTS_API_KEY` is present without reading
its value) and `facet doctor speak --full` (sends a non-billing `GET`
to `https://api.elevenlabs.io/v1/user`).

## Outputs

A real run saves `speak.mp3` beside the piece and answers the receipt's
`audio` object: `provider`, `model`, `state = "generated"`, `files`,
and the `cost` the dry run quoted. `verify` checks that the receipt's
`model` and `cost` match the inputs and that the file exists beside the
receipt. `preview` writes `<receipt>.preview.json` (`preview = 1`,
`kind = "audio"`, `summary`, `provider`, `model`, `cost_estimate`,
`audios`) for the `audio` viewer. Vendor errors never echo the key,
and the key appears in no receipt, preview, log, or error.

## Bundled example

- `packages/byok-tts/examples/catalogue.toml` — copy with
  `facet example byok-tts.speak` and dry-run with
  `facet run catalogue.toml --dry-run`.
