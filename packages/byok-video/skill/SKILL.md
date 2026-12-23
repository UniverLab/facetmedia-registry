---
name: byok-video
description: Render a short clip with a paid model on your own API key, with the cost stated before anything is spent.
---
# byok-video

`byok-video.clip` renders a short clip with the paid Seedance model,
billed to your own key. It is new, not a replacement: video has no
local generative default — `hyperframes` and `shorts` assemble, they do
not generate — so an agent names this capability only when the piece
asks for a paid model, and states the cost before spending it.

## When to use

- When the piece asks for a paid generated clip by name and assembly
  cannot take the call.
- When a dry run must come first: `facet run <piece> --dry-run`
  estimates the cost from the duration alone, names the missing secret,
  and sends nothing. The dry run needs no credentials and reads no key.
- When anything else is asked for — assembly, a local still, a post —
  leave this package alone: it only renders clips on your key.

## Pieces

```toml
capability = "byok-video.clip"

[inputs]
prompt = "A vice jaw closing on a brass rod, macro, slow push-in."
model = "seedance-1-0-pro"
duration-seconds = 5
```

`prompt` holds the one shot to render. `model` is the paid model;
`seedance-1-0-pro` is the only model this adapter renders.
`duration-seconds` is the whole-seconds length, two to twelve.

The bundled `examples/vice.toml` is the same shape; dry-run it with
`facet run vice.toml --dry-run`.

## Pricing and data

Prices are the adapter's declared estimates in USD, billed by the vendor
to your key; the dry run quotes them before anything is spent.

| Model | Billing unit | Declared price |
| --- | --- | --- |
| `seedance-1-0-pro` | second | $0.10 per second |

The vendor receives the prompt and the duration and returns the clip;
it keeps them under its own retention policy (see the sources file).
Facet keeps the key out of everything it writes: receipts, previews,
logs and errors carry the model and the cost, never the key.

## Authentication

The agent never handles a secret: it never asks the user to paste one
into the conversation, and it never runs `facet secret set` with a
value. The guided way to connect is `facet auth login byok-video`: it
walks the user through storing `byok-video-api-key` — the Seedance API
key from the console, with billing enabled on their account. In a
non-interactive shell, connecting is the user's own work in their own
terminal instead, typed at a hidden prompt so it never rides a command
line: `facet secret set byok-video byok-video-api-key`. The user
confirms with `facet doctor clip --full`: it asks the vendor who the
key belongs to without spending anything.

Usual failures: `byok-video-api-key is not stored` means the step above
was skipped; `the vendor refused the key` means the key is mistyped,
revoked, or has no billing behind it — create a new one in the same
console screen and store it again.

## Judging the result

The dry run answers one entry with the rendered `prompt`, `model`,
`seconds`, `account` (`(not set)`, nothing is read), `warnings` and
`cost` (`model`, `units`, `unit`, `amount`, `currency`). Read the cost
before confirming: each second bills.

A real run saves `clip.mp4` beside the piece and answers the receipt's
`video` object — provider `ByteDance Seedance`, the model, state
`generated`, the file, and the same `cost` the dry run quoted. `verify`
checks the file exists beside the piece and the receipt's model and
cost match the inputs. `preview` writes the video schema's preview
beside the receipt: the file, the model and the cost estimate, never
the key.

## Pitfalls

- **New, not a replacement.** Assembly stays where it was; this
  package adds paid generation beside it, never under it.
- **The key never lands in the repo.** It travels only in this
  runner's own HTTPS Authorization header; anything that quotes it back
  is a bug, not a receipt.
- **Seconds bill.** Keep `duration-seconds` short while trying ideas;
  the dry run is the place that states the total.
