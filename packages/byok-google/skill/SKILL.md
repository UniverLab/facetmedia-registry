---
name: byok-google
description: Generate images with a Gemini image model on your own Google key (experimental), with the cost stated before anything is spent.
---
# byok-google

> **Experimental.** Marked experimental until the owner has tested it
> with a real key. The local default stays `comfy.still`.

`byok-google.generate` renders images with a Gemini image model, billed to
the person's own Google account. It is the explicit opt-in beside the
local default: facet creation tools are local first, and this package
never replaces `comfy.still`. An agent names this capability only when
the piece asks for a paid model, and states the cost before spending it.
Every image carries a SynthID watermark.

## When to use

- When the piece asks for a paid Gemini image model by name and the
  local default cannot take the call.
- Before a paid run, quote the cost yourself from `prices.toml` (the
  per-image price for the model and size). The run needs the stored key;
  without it the run fails closed and names `facet auth login byok-google`.
- When anything else is asked for (a local still, a post, a release),
  leave this package alone: it only generates images on your key.

## Pieces

```toml
capability = "byok-google.generate"

[inputs]
prompt = "A workbench vice in cast aluminium, three-quarter view, soft daylight."
model = "gemini-nano-banana-3"
size = "1K"
```

`prompt` holds the one scene to render. `model` is `gemini-nano-banana-3`
(default), `gemini-nano-banana-2.1`, `gemini-3.1-flash-lite-image` or
`gemini-3.1-flash-image`. `size` is `0.5K`, `1K` (default), `2K`, `4K` or
`8K`; each model offers only some of them, and a size the model lacks is
refused before anything is sent.

The bundled `examples/workbench.toml` is the same shape; copy it with
`facet example byok-google.generate` and run it through facet.

## Pricing and data

Prices are per image in USD, from `prices.toml` (price date 2026-12-23,
read from each model's page on ai.google.dev/gemini-api/docs/models). The
paid tier is billed to your own Google account; facet never sees the charge.

| Model | Size | USD per image |
| --- | --- | --- |
| `gemini-nano-banana-3` | 1K, 2K, 4K, 8K | 0.0336, 0.0504, 0.113, 0.3402 |
| `gemini-nano-banana-2.1` | 1K, 2K, 4K | 0.0336, 0.0504, 0.113 |
| `gemini-3.1-flash-lite-image` | 1K | 0.0336 |
| `gemini-3.1-flash-image` | 0.5K, 1K, 2K, 4K | 0.045, 0.067, 0.101, 0.151 |

The vendor receives the prompt and returns the image under its own
retention policy (see `skill/references/sources.md`). Facet keeps the key
out of everything it writes: assets, previews, logs and errors carry the
model, size and cost, never the key.

The prompt is kept in the record next to the image (`<file>.facet.json`, under `provenance.params`), not inside the file: the saved PNG holds exactly the bytes the vendor returned. The record next to the image lists the model that made it, so facet's publishing counts the image as AI-generated (see the backend-owned models section of facet's adding-a-package guide).

## Authentication

The agent never handles a secret: it never asks the user to paste one
into the conversation, and it never runs `facet secret set` with a
value. The guided way to connect is `facet auth login byok-google`: it
walks the user through storing `byok-google-api-key`, a Gemini API key
created with Create API key in Google AI Studio, with billing set up
under Set up billing, and a Monthly spend cap under Spend, Edit spend
cap. In a non-interactive shell, connecting is the user's own work in
their own terminal: `facet secret set byok-google byok-google-api-key`,
typed at a hidden prompt.

The user confirms with `facet doctor generate --full`: it asks Google
with a free models listing, generating nothing, and reports whether the
key works, or which fix applies: a wrong or revoked key, missing billing,
a rejected key, or a spend cap or quota reached.

## Judging the result

Read the cost in `prices.toml` before the run: each image bills.

Before a run, `facet run byok-google.generate <piece> --dry-run` quotes the estimated cost with no key stored, no network call and no file written. A real run asks you to confirm that quote on a terminal; `--yes` confirms it without asking, and the run prints the line `quote: <amount> USD (...)` before Google is called. Without a terminal and without `--yes`, the run exits 11 and Google is never called. A second run into the same folder is refused before Google is called. The record names the model, so the publish counts each image as AI-generated.

A real run returns the one image as an entry in the `assets` list:
`file` `image-1.png`, `kind` `image`, `mime` `image/png`, `properties`
(pixel size and format), and `params` with `provider` `Google`, the
`model`, `size`, state `generated`, the estimated `cost` (with its basis
`estimate` and price date), and `usage` as the response reports it, only
when it reports any. `verify` re-opens the file as a PNG and checks its
shorter side against the manifest's `side_min` threshold. `preview` writes
`<name>.preview.json` per asset, and `facet check` on the produced piece passes.

## Pitfalls

- **Local first.** The local image stays the default; this package is
  explicit per call, never a silent fallback.
- **The key never lands in the repo.** It travels only in the runner's
  own HTTPS `x-goog-api-key` header; anything that quotes it back is a bug.
- **A timeout may still bill.** When a generation times out or the
  connection drops after the request was sent, the error says it may
  have been charged. The package does not retry on its own.
- **A paid answer is never discarded.** A 5xx answer says it may have been
  charged. A success with no readable image saves the raw answer as
  `raw-answer.json` beside the piece (key removed) and says it was probably
  charged.
