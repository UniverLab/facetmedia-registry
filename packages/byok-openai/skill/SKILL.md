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
- Before a paid run, quote the cost yourself from `prices.toml` (the
  per-still price for the model, quality and size, times `n`). The run needs
  the stored key; without it the run fails closed and names
  `facet auth login byok-openai`.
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

## Reference images, mask and background

Three optional controls ride on the same call. A piece that sets none of them
sends the same request as before.

- `references`: one to 16 reference images, each `{path = "..."}` resolved
  beside the piece. Each file must be a PNG, JPEG or WebP; the runner reads its
  signature, not its name. With references the call goes to OpenAI's edit
  endpoint, with the images in the order given.
- `mask`: a PNG with an alpha channel (RGBA or grey with alpha), the same
  pixel width and height as the first reference. A mask needs references, and
  a WebP first reference is refused because its size cannot be read here.
- `background`: `auto`, `transparent` or `opaque`. `transparent` needs the PNG
  the asset is. It works with or without references.

Each image's `image_url` string, with its data prefix and base64, may be at most
20,971,520 characters, which is about 15 MB of raw bytes per file; a larger file is refused.

Every refusal happens before any network call, any spend and any key read, and
names what to fix. The quote says that input images are billed on top at the
image-input rate in `prices.toml`, and it does not estimate their tokens:
OpenAI documents no token count per input image. A real run records the image,
text and output token counts the response states, when it states them. The
record keeps SHA-256 digests of the references and the mask, never their paths
or bytes.

Reference images and the mask leave this computer and go to OpenAI. Send only
images you have the right to send.

The bundled `examples/workbench.toml` is the same shape; copy it with
`facet example byok-openai.generate` and run it through facet.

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
run reports the token usage the response states. The vendor receives
the prompt and returns the stills under its own retention policy (see
`skill/references/sources.md`). Facet keeps the key out of everything it
writes: assets, previews, logs and errors carry the model, quality,
size and cost, never the key.

The prompt is kept in the record next to the image (`<file>.facet.json`, under `provenance.params`), not inside the file: each saved PNG holds exactly the bytes the vendor returned. The record next to the image lists the model that made it, so facet's publishing counts the image as AI-generated (see the backend-owned models section of facet's adding-a-package guide).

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

Read the cost in `prices.toml` before the run: each still bills.

Before a run, `facet run byok-openai.generate <piece> --dry-run` quotes the estimated cost with no key stored, no network call and no file written. A real run asks you to confirm that quote on a terminal; `--yes` confirms it without asking, and the run prints the line `quote: <amount> USD (...)` before OpenAI is called. Without a terminal and without `--yes`, the run exits 11 and OpenAI is never called. A second run into the same folder is refused before OpenAI is called. The record names the model, so the publish counts each still as AI-generated.

A real run returns one entry per still in the `assets` list: `file`
`still-N.png`, `name` `still-N`, `kind` `image`, `mime` `image/png`,
`properties` (pixel size and format), and `params` with `provider`
`OpenAI`, the `model`, `quality`, `size`, state `generated`, the estimated
`cost` (with its basis `estimate` and price date), and `usage` as the
response reports it, only when it reports any. `verify` re-opens each
file as a PNG at one of the sizes the vendor renders and checks its
shorter side against the manifest's `side_min` threshold. `preview` writes `<name>.preview.json` per still, and
`facet check` on the produced piece passes.

## Pitfalls

- **Local first.** The local still stays the default; this package is
  explicit per call, never a silent fallback.
- **The key never lands in the repo.** It travels only in this runner's
  own HTTPS Authorization header; anything that quotes it back is a bug.
- **Count before calling.** `n` renders up to four stills and each one
  bills; multiply the per-still price in `prices.toml` by `n` before the run.
- **A timeout may still bill.** When a generation times out or the
  connection drops after the request was sent, the error says it may
  have been charged. The package does not retry on its own.
- **A paid answer is never discarded.** A 5xx answer says it may have been
  charged. A success with no readable still saves the raw answer as
  `raw-answer.json` beside the piece (key removed) and says it was probably
  charged.
