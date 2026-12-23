---
name: byok-openai
description: Generate stills with a GPT Image model on your own OpenAI key (experimental), with the cost stated before anything is spent.
---
# byok-openai

> **Experimental.** Marked experimental until the owner has tested it
> with a real key. The local default stays `comfy.still`.

`byok-openai.generate` renders stills with a GPT Image model, billed to
the person's own OpenAI account. It is the explicit opt-in beside the
local default: facet creation tools are local first, and this package
never replaces `comfy.still`. An agent names this capability only when
the piece asks for a paid model, and states the cost before spending it.

## When to use

- When the piece asks for a paid OpenAI image model by name and the
  local default cannot take the call.
- When a dry run must come first: `facet run <piece> --dry-run`
  quotes the cost from the inputs alone, names the missing secret, and
  sends nothing. The dry run needs no credentials and reads no key.
- When anything else is asked for — a local still, a post, a release —
  leave this package alone: it only generates stills on your key.

## Pieces

```toml
capability = "byok-openai.generate"

[inputs]
prompt = "A workbench vice in cast aluminium, three-quarter view, soft daylight."
model = "gpt-image-2.5-flare"
quality = "medium"
size = "1024x1024"
n = 2
```

`prompt` holds the one scene to render. `model` is `gpt-image-2.5-flare`
(default) or `gpt-image-2.5-sunburst`. `quality` is `low`, `medium`
(default), `high`, `xhigh` or `max`, and it is always sent. `size` is one
of `1024x1024`, `1536x1024`, `1024x1536`. `n` renders one to four
stills, saved beside the piece as `still-1.png` and on.

The bundled `examples/workbench.toml` is the same shape; dry-run it with
`facet run workbench.toml --dry-run`.

## Pricing and data

Prices are per image in USD, from `prices.toml` (price date 2026-12-23,
read from the OpenAI image guide and pricing page). The paid tier is
billed to your own OpenAI account; facet never sees the charge.

| Model | Quality | 1024x1024 | 1024x1536 or 1536x1024 |
| --- | --- | --- | --- |
| `gpt-image-2.5-flare`, `gpt-image-2.5-sunburst` | low | $0.00588 | $0.00474 |
| same | medium | $0.01317 | $0.01029 |
| same | high | $0.05268 | $0.04116 |
| same | xhigh | $0.09366 | $0.07377 |
| same | max | $0.21072 | $0.16464 |

Input tokens (text $5 and image $8 per million) are billed on top; the
receipt reports the token usage the response states. The vendor receives
the prompt and returns the stills under its own retention policy (see
`skill/references/sources.md`). Facet keeps the key out of everything it
writes: receipts, previews, logs and errors carry the model, quality,
size and cost, never the key.

## Authentication

The agent never handles a secret: it never asks the user to paste one
into the conversation, and it never runs `facet secret set` with a
value. The guided way to connect is `facet auth login byok-openai`: it
walks the user through storing `byok-openai-api-key`, an OpenAI API key
created under API keys, with a payment method and credits under Billing,
a monthly spend limit with Enforce a hard limit on, and API Organization
Verification where GPT Image requires it. In a non-interactive shell,
connecting is the user's own work in their own terminal: `facet secret
set byok-openai byok-openai-api-key`, typed at a hidden prompt.

The user confirms with `facet doctor generate --full`: it asks OpenAI
with a free models listing, spending nothing, and reports whether the
key works, or which of the three fixes applies: a wrong or revoked key,
missing API Organization Verification, or missing billing.

## Judging the result

The dry run answers one entry with the rendered `prompt`, `model`,
`quality`, `size`, `images` count, `account` (`(not set)`, nothing is
read), `warnings` and `cost` (`model`, `quality`, `size`, `units`,
`unit`, `amount`, `currency`, `basis` = `estimate`, `price_date`). Read
the cost before confirming: each still bills.

A real run answers the receipt's `image` object — provider `OpenAI`, the
model, quality, size, state `generated`, one file per still, the same
`cost` the dry run quoted, and `usage` as the response reports it.
`verify` checks every receipt file exists beside the piece and that the
model, quality, size and cost match the inputs; a cost that claims to be
provider-reported is refused, since OpenAI reports tokens, not a cost.

## Pitfalls

- **Local first.** The local still stays the default; this package is
  explicit per call, never a silent fallback.
- **The key never lands in the repo.** It travels only in this runner's
  own HTTPS Authorization header; anything that quotes it back is a bug.
- **Count before calling.** `n` renders up to four stills and each one
  bills; the dry run states the total.
- **A timeout may still bill.** When a generation times out or the
  connection drops after the request was sent, the error says it may
  have been charged. The package does not retry on its own.
- **A paid answer is never discarded.** A 5xx answer says it may have been
  charged. A success with no readable still saves the raw answer as
  `raw-answer.json` beside the piece (key removed) and says it was probably
  charged.
