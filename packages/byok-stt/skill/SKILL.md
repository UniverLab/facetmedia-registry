---
name: byok-stt
description: Transcribe audio with a paid model on your own API key, with the cost stated before anything is spent.
---
# byok-stt

`byok-stt.transcribe` transcribes a recording with the paid Deepgram
model, billed to your own key. It is the explicit opt-in beside the
local default: facet creation tools are local first, and this package
never replaces `whisper.transcribe` — an agent names this capability
only when the piece asks for a paid model, and states the cost before
spending it.

## When to use

- When the piece asks for a paid transcription model by name and the
  local models cannot take the call.
- When a dry run must come first: `facet run <piece> --dry-run`
  measures the audio, estimates the cost and names the missing secret,
  and sends nothing. The dry run needs no credentials and reads no key.
- When anything else is asked for — a local transcription, a post, a
  release — leave this package alone: it only transcribes on your key.

## Pieces

```toml
capability = "byok-stt.transcribe"

[inputs]
audio = "entrevista.wav"
model = "nova-3"
```

`audio` is the recording in the piece. `model` is the paid model;
`nova-3` is the only model this adapter transcribes.

The bundled `examples/interview.toml` is the same shape (bring your own
recording); dry-run it with `facet run interview.toml --dry-run`.

## Pricing and data

Prices are the adapter's declared estimates in USD, billed by the vendor
to your key; the dry run quotes them before anything is spent.

| Model | Billing unit | Declared price |
| --- | --- | --- |
| `nova-3` | minute | $0.0043 per minute |

WAV audio measures exactly; anything else estimates the duration from
the file size and says so in the dry run's warnings. The vendor receives
the audio and returns the transcript; it keeps them under its own
retention policy (see the sources file). Facet keeps the key out of
everything it writes: receipts, previews, logs and errors carry the
model and the cost, never the key.

## Authentication

The agent never handles a secret: it never asks the user to paste one
into the conversation, and it never runs `facet secret set` with a
value. The guided way to connect is `facet auth login byok-stt`: it
walks the user through storing `byok-stt-api-key` — the Deepgram API
key from the console, with billing enabled on their project. In a
non-interactive shell, connecting is the user's own work in their own
terminal instead, typed at a hidden prompt so it never rides a command
line: `facet secret set byok-stt byok-stt-api-key`. The user confirms
with `facet doctor transcribe --full`: it asks the vendor who the key
belongs to without spending anything.

Usual failures: `byok-stt-api-key is not stored` means the step above
was skipped; `the vendor refused the key` means the key is mistyped,
revoked, or has no billing behind it — create a new one in the same
console screen and store it again.

## Judging the result

The dry run answers one entry with the `audio` name, `model`,
`seconds`, `account` (`(not set)`, nothing is read), `warnings` and
`cost` (`model`, `units`, `unit`, `amount`, `currency`). Read the cost
before confirming: each minute bills.

A real run saves the `<name>.json` timed sidecar beside the piece and
answers the receipt's `text` object — provider `Deepgram`, the model,
state `transcribed`, the file, and the same `cost` the dry run quoted.
`verify` checks the sidecar exists beside the piece and holds timed
words. `preview` writes the text schema's preview beside the receipt:
the file, the model and the cost estimate, never the key.

## Pitfalls

- **Local first.** The local transcription stays the default; this
  package is explicit per call, never a silent fallback.
- **The key never lands in the repo.** It travels only in this
  runner's own HTTPS Authorization header; anything that quotes it back
  is a bug, not a receipt.
- **WAV measures, the rest guesses.** A non-WAV dry run estimates from
  size; convert to WAV first when the quote must be exact.
