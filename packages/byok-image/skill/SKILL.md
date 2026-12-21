---
name: byok-image
description: Generate stills with a paid image model on your own API key, with the cost stated before anything is spent.
---
# byok-image

`byok-image.generate` renders stills with a paid image model, billed to
your own key. It is the explicit opt-in beside the local default: facet
creation tools are local first, and this package never replaces
`comfy.still` — an agent names this capability only when the piece asks
for a paid model, and states the cost before spending it.

## When to use

- When the piece asks for a paid image model by name and the local
  default cannot take the call.
- When a dry run must come first: `facet run <piece> --dry-run`
  estimates the cost from the inputs alone, names the missing secret,
  and sends nothing. The dry run needs no credentials and reads no key.
- When anything else is asked for — a local still, a post, a release —
  leave this package alone: it only generates stills on your key.

## Pieces

```toml
capability = "byok-image.generate"

[inputs]
prompt = "A workbench vice in cast aluminium, three-quarter view, soft daylight."
model = "gpt-image-1"
size = "1024x1024"
n = 2
```

`prompt` holds the one scene to render. `model` is the paid model;
`gpt-image-1` is the only model this adapter speaks. `size` is one of
`1024x1024`, `1536x1024`, `1024x1536`. `n` renders one to four stills,
saved beside the piece as `still-1.png` and on.

The bundled `examples/workbench.toml` is the same shape; dry-run it with
`facet run workbench.toml --dry-run`.

## Pricing and data

Prices are the adapter's declared estimates in USD, billed by the vendor
to your key; the dry run quotes them before anything is spent.

| Model | Billing unit | Declared price |
| --- | --- | --- |
| `gpt-image-1` | still | $0.02 per still |

The vendor receives the prompt and returns the stills; it keeps them
under its own retention policy (see the sources file). Facet keeps the
key out of everything it writes: receipts, previews, logs and errors
carry the model and the cost, never the key.

## Authentication

The agent never handles a secret: it never asks the user to paste one
into the conversation, and it never runs `facet secret set` with a
value. The guided way to connect is `facet auth login byok-image`: it
walks the user through storing `byok-image-api-key` — the vendor API
key from the dashboard, with billing enabled on their account. In a
non-interactive shell, connecting is the user's own work in their own
terminal instead, typed at a hidden prompt so it never rides a command
line: `facet secret set byok-image byok-image-api-key`. The user
confirms with `facet doctor generate --full`: it asks the vendor who
the key belongs to without spending anything.

Usual failures: `byok-image-api-key is not stored` means the step above
was skipped; `the vendor refused the key` means the key is mistyped,
revoked, or has no billing behind it — create a new one in the same
dashboard screen and store it again.

## Judging the result

The dry run answers one entry with the rendered `prompt`, `model`,
`size`, `images` count, `account` (`(not set)`, nothing is read),
`warnings` and `cost` (`model`, `units`, `unit`, `amount`,
`currency`). Read the cost before confirming: each still bills.

A real run answers the receipt's `image` object — provider `OpenAI`,
the model, state `generated`, one file per still, and the same `cost`
the dry run quoted. `verify` checks every receipt file exists beside
the piece and the receipt's model and cost match the inputs. `preview`
writes the image schema's preview beside the receipt: the files, the
model and the cost estimate, never the key.

## Pitfalls

- **Local first.** The local still stays the default; this package is
  explicit per call, never a silent fallback.
- **The key never lands in the repo.** It travels only in this
  runner's own HTTPS Authorization header; anything that quotes it back
  is a bug, not a receipt.
- **Count before calling.** `n` renders up to four stills and each one
  bills; the dry run is the place that states the total.
