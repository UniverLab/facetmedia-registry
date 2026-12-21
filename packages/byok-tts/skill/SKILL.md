---
name: byok-tts
description: Narrate text with a paid voice on your own API key, with the cost stated before anything is spent.
---
# byok-tts

`byok-tts.speak` narrates text with a paid ElevenLabs voice, billed to
your own key. It is the explicit opt-in beside the local default: facet
creation tools are local first, and this package never replaces
`kokoro.speak` — an agent names this capability only when the piece asks
for a paid voice, and states the cost before spending it.

## When to use

- When the piece asks for an ElevenLabs voice by id and the local
  voices cannot take the call.
- When a dry run must come first: `facet run <piece> --dry-run`
  counts the characters, estimates the cost and names the missing
  secret, and sends nothing. The dry run needs no credentials and reads
  no key.
- When anything else is asked for — a local narration, a post, a
  release — leave this package alone: it only narrates on your key.

## Pieces

```toml
capability = "byok-tts.speak"

[inputs]
text = "En este laboratorio probamos una voz generada para el catálogo."
voice-id = "pNInz6obpgDQGcFmaJgB"
model = "eleven_multilingual_v2"
```

`text` holds the one passage to narrate. `voice-id` is the ElevenLabs
voice id, copied from the voices screen, not the voice name. `model` is
the paid model; `eleven_multilingual_v2` is the only model this adapter
speaks.

The bundled `examples/catalogue.toml` is the same shape; dry-run it
with `facet run catalogue.toml --dry-run`.

## Pricing and data

Prices are the adapter's declared estimates in USD, billed by the vendor
to your key; the dry run quotes them before anything is spent.

| Model | Billing unit | Declared price |
| --- | --- | --- |
| `eleven_multilingual_v2` | 1,000 characters | $0.30 per 1,000 characters |

The vendor receives the text and the voice id and returns the audio; it
keeps them under its own retention policy (see the sources file). Facet
keeps the key out of everything it writes: receipts, previews, logs and
errors carry the model and the cost, never the key.

## Authentication

The agent never handles a secret: it never asks the user to paste one
into the conversation, and it never runs `facet secret set` with a
value. The guided way to connect is `facet auth login byok-tts`: it
walks the user through storing `byok-tts-api-key` — the ElevenLabs API
key from the workspace settings, with billing enabled. In a
non-interactive shell, connecting is the user's own work in their own
terminal instead, typed at a hidden prompt so it never rides a command
line: `facet secret set byok-tts byok-tts-api-key`. The user confirms
with `facet doctor speak --full`: it asks the vendor who the key
belongs to without spending anything.

Usual failures: `byok-tts-api-key is not stored` means the step above
was skipped; `the vendor refused the key` means the key is mistyped,
revoked, or has no billing behind it — create a new one in the same
settings screen and store it again.

## Judging the result

The dry run answers one entry with the `chars` count, `voice`, `model`,
`account` (`(not set)`, nothing is read), `warnings` and `cost`
(`model`, `units`, `unit`, `amount`, `currency`). Read the cost before
confirming: each thousand characters bills.

A real run saves `speak.mp3` beside the piece and answers the receipt's
`audio` object — provider `ElevenLabs`, the model, state `generated`,
the file, and the same `cost` the dry run quoted. `verify` checks the
file exists beside the piece and the receipt's model and cost match the
inputs. `preview` writes the audio schema's preview beside the receipt:
the file, the model and the cost estimate, never the key.

## Pitfalls

- **Local first.** The local voices stay the default; this package is
  explicit per call, never a silent fallback.
- **The key never lands in the repo.** It travels only in this
  runner's own HTTPS Authorization header; anything that quotes it back
  is a bug, not a receipt.
- **Copy the id, not the name.** A voice name the dashboard shows is
  not the `voice-id` the endpoint takes; the dry run cannot catch the
  swap, the run fails it.
