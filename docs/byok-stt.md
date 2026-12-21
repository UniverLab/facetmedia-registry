# byok-stt

User-facing notes for the `byok-stt` package: `byok-stt.transcribe`
transcribes audio with a paid Deepgram model on your own API key. Local
models stay the default everywhere; this package is explicit per call,
never a silent fallback.

## Inputs

| Input | Type | Bounds / values | Default when omitted |
| --- | --- | --- | --- |
| `audio` | path | the recording in the piece | — (required) |
| `model` | enum | `nova-3` | `nova-3` |

Example piece fragment:

```toml
capability = "byok-stt.transcribe"

[inputs]
audio = "entrevista.wav"
model = "nova-3"
```

## Cost

The adapter declares its estimates in USD and the dry run quotes them
from the duration alone, with no credentials: `nova-3` bills $0.0043
per minute, so the estimate is `minutes × $0.0043`. WAV audio measures
exactly; other formats estimate from size and say so. The vendor bills
your key; facet never sees the charge.

## Authentication

The agent never handles a secret. Connect with `facet auth login
byok-stt`, which stores `byok-stt-api-key`; confirm with `facet doctor
transcribe --full`.

## Outputs

A real run saves the `<name>.json` timed sidecar beside the piece and
answers the receipt's `text` object: provider, model, state
`transcribed`, the file, and the cost the dry run quoted. `verify`
checks the sidecar exists and holds timed words; `preview` writes the
preview with the file, the model and the cost estimate. The key appears
in none of them.
