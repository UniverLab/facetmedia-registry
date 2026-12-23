# byok-stt

User-facing notes for the `byok-stt` package (`facet = "voice"`,
provider `Deepgram`, version `0.1.0`): `byok-stt.transcribe` transcribes
audio with a paid Deepgram model on your own API key. Local models stay
the default everywhere — this package never replaces
`whisper.transcribe` and is explicit per call, never a silent fallback.

The adapter uses Python 3.12 stdlib HTTPS only (no vendor SDK),
licensed **MIT**, targeting Linux (`gpu = false`, `ram_gb = 1`,
`disk_gb = 0.2`, `exclusive = false`). Vendor documentation and data
retention links are recorded in
`packages/byok-stt/skill/references/sources.md`.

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

## Cost and dry run

The adapter declares its estimates in USD and `facet run <piece>
--dry-run` quotes them from the duration alone, with no credentials and
no network call: `nova-3` bills $0.0043 per minute, calculated as
`minutes = round(seconds / 60, 4)` and
`amount = round(minutes × 0.0043, 4)`. WAV audio measures exact frame
duration; other formats estimate duration assuming 16,000 bytes/s and
add a dry-run warning. The vendor bills your key; facet never sees the
charge.

The dry run returns a `texts` entry with `audio`, `model`, `seconds`,
`account = "(not set)"`, per-item `warnings`, and `cost` (`model`,
`units`, `unit`, `amount`, `currency`), plus group `warnings` naming
the missing secret fix when `FACET_SECRET_BYOK_STT_API_KEY` is not set,
noting that local models stay the default, and confirming no network
call or key read occurred.

## Authentication and diagnostics

The agent never handles a secret. Connect interactively with
`facet auth login byok-stt`, which stores `byok-stt-api-key` (or in a
non-interactive shell, run `facet secret set byok-stt byok-stt-api-key`
yourself in your own terminal).

The key is read via `secret("byok-stt-api-key")` only in `run` and
`doctor --full`, and travels only in the HTTPS `Authorization: Bearer`
header to
`https://api.deepgram.com/v1/listen?model=nova-3&smart_format=true`
(and `https://api.deepgram.com/v1/projects` during `doctor --full`).
Missing keys fail closed and name `facet auth login byok-stt`.

Check setup with `facet doctor transcribe` (`quick` depth checks
`imports` and whether `FACET_SECRET_BYOK_STT_API_KEY` is present
without reading its value) and `facet doctor transcribe --full` (sends
a non-billing `GET` to `https://api.deepgram.com/v1/projects`).

## Outputs

A real run saves the `<name>.json` timed sidecar beside the piece and
answers the receipt's `text` object: `provider`, `model`,
`state = "transcribed"`, `files`, and the `cost` the dry run quoted.
`verify` checks that the receipt's `model` matches the inputs, that
each sidecar exists beside the receipt as valid JSON containing a
non-empty `words` list, and that the receipt's `cost` matches the cost
computed from the input audio duration. `preview` writes `<receipt>.preview.json` (`preview = 1`,
`kind = "text"`, `summary`, `provider`, `model`, `cost_estimate`,
`texts`) for the `generic` viewer. Vendor errors never echo the key,
and the key appears in no receipt, preview, log, or error.

## Bundled example

- `packages/byok-stt/examples/interview.toml` (with bundled
  `packages/byok-stt/examples/entrevista.wav`) — copy with
  `facet example byok-stt.transcribe` and dry-run with
  `facet run interview.toml --dry-run`.
