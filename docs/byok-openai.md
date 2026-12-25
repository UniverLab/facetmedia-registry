# byok-openai

> **Experimental.** This package is marked experimental until its owner has
> tested it with a real OpenAI key. Local models stay the default
> everywhere.

User-facing notes for the `byok-openai` package (`facet = "image"`,
provider `OpenAI`, version `0.7.0`): `byok-openai.generate` renders
stills with a GPT Image model on your own OpenAI key. The paid tier is
billed to your own OpenAI account, not to facet. This package never
replaces `comfy.still` and is explicit per call, never a silent fallback.

The adapter uses Python 3.12 stdlib HTTPS only (no vendor SDK), licensed
**MIT**, targeting Linux (`gpu = false`, `ram_gb = 1`, `disk_gb = 0.2`,
`exclusive = false`). Vendor documentation links are recorded in
`packages/byok-openai/skill/references/sources.md`.

## Models and prices

Prices are per image in USD, read 2026-12-23 from the OpenAI image guide
(Calculating costs) and stored in `packages/byok-openai/prices.toml`.
Both models are quoted the same way.

| Quality | 1024x1024 | 1024x1536 or 1536x1024 |
| --- | --- | --- |
| low | $0.00588 | $0.00474 |
| medium (default) | $0.01317 | $0.01029 |
| high | $0.05268 | $0.04116 |
| xhigh | $0.09366 | $0.07377 |
| max | $0.21072 | $0.16464 |

Models: `gpt-image-2.5-flare` (default) and `gpt-image-2.5-sunburst`.
`gpt-image-1` is not offered. Token rates, read 2026-12-23 from the
OpenAI pricing page, are output 30, text input 5 and image input 8 USD
per million tokens; input tokens are billed on top of the image cost.

## Inputs

| Input | Type | Bounds / values | Default when omitted |
| --- | --- | --- | --- |
| `prompt` | string | the scene to render | — (required) |
| `model` | enum | `gpt-image-2.5-flare`, `gpt-image-2.5-sunburst` | `gpt-image-2.5-flare` |
| `quality` | enum | `low`, `medium`, `high`, `xhigh`, `max` | `medium` |
| `size` | enum | `1024x1024`, `1536x1024`, `1024x1536` | `1024x1024` |
| `n` | integer | 1 to 4 | `1` |
| `references` | array of `{path}` | 1 to 16 PNG, JPEG or WebP files | none: no edit |
| `mask` | path | a PNG with alpha, the first reference's size; needs `references` | none |
| `background` | enum | `auto`, `transparent`, `opaque` | none: the vendor's default |

Example piece fragment:

```toml
capability = "byok-openai.generate"

[inputs]
prompt = "A workbench vice in cast aluminium, three-quarter view, soft daylight."
model = "gpt-image-2.5-flare"
quality = "medium"
size = "1024x1024"
n = 1
```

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

## Cost

The cost is the per-image price for the model, quality and size, from the
price table `prices.toml` in the package, multiplied by `n` and rounded to
six decimals. Read it there before you run: each still bills to your own
OpenAI account, and facet never sees the charge. The quality is always
sent with the request. The run records that price as an estimate
(`basis = "estimate"`, with the price date); it is never labelled as
provider-reported.

Before a run, `facet run byok-openai.generate <piece> --dry-run` quotes the estimated cost with no key stored, no network call and no file written. A real run asks you to confirm that quote on a terminal; `--yes` confirms it without asking, and the run prints the line `quote: <amount> USD (...)` before OpenAI is called. Without a terminal and without `--yes`, the run exits 11 and OpenAI is never called. A second run into the same folder is refused before OpenAI is called.

## Authentication and diagnostics

The agent never handles a secret. Connect interactively with
`facet auth login byok-openai`, which stores `byok-openai-api-key`
(or in a non-interactive shell, run `facet secret set byok-openai
byok-openai-api-key` yourself in your own terminal).

Sign-in steps, in order: open the OpenAI platform and create an API key
under API keys; add a payment method and credits under Billing; set
Monthly spend limit under Limits, Spend, Edit spend limit, with Enforce
a hard limit turned on (a spend alert only notifies, and enforcement can
overshoot slightly); GPT Image models may require API Organization
Verification before the first call. Sources: the OpenAI spend-limits and
image-generation guides, read 2026-12-23.

The key is read via `secret("byok-openai-api-key")` only in `run` and
`doctor --full`, and travels only in the HTTPS `Authorization: Bearer`
header to `https://api.openai.com/v1/images/generations` (and
`https://api.openai.com/v1/models` during `doctor --full`). Missing keys
fail closed and name `facet auth login byok-openai`.

Check setup with `facet doctor generate` (`quick` depth checks `imports`
and whether the key is stored, without reading its value) and
`facet doctor generate --full` (sends a free, non-billing `GET` to the
models listing). The full check names one outcome in plain words: the
key works; the key is wrong or revoked; API Organization Verification is
missing; or billing is missing or the credits are used up. Each outcome
names its fix. The key is never printed or stored outside the secret
store.

## Timeouts and retries

Every network call has a timeout: 300 seconds for a generation, 30
seconds for the key check. A generation is attempted once. When the
connection drops or times out after the request was sent, the error says
the generation may still have been charged, and the package does not
retry on its own. An OpenAI answer with HTTP 5xx says the same. An HTTP 4xx
refusal is one line on stderr, `refused: <what happened, and what to do>
(vendor said: <OpenAI's message>)`, and exits 1: no image and no receipt.
No credit (HTTP 402, or a 429 with `insufficient_quota` or a message that says no credits), too many requests
(other 429, with the `Retry-After` seconds, 60 when absent), and a refused
key (401 or 403) each say something different. The vendor message is cut to
200 characters with the key removed, and no run of six characters of the key
is shown.

When OpenAI answers success but no still can be read from the answer, the
package saves the raw answer as `raw-answer.json` beside the piece, with
the key removed, and says the generation was probably charged and names
that file. Check the file before running again.

## Outputs

A real run saves `still-1.png`, `still-2.png` and so on beside the piece.
Each still is one entry in the run's `assets` list, a regular image asset:
`file`, `name` (`still-1`, `still-2`, ...), `kind = "image"`,
`mime = "image/png"`, `properties` (the pixel `width` and `height` measured
from the file, and `format = "PNG"`) and `params`: `provider`, `model`,
`quality`, `size`, `state = "generated"`, `cost` (the estimate from
`prices.toml`, with its basis and price date), and `usage` as the response
reports it, only when it reports any. The cost estimate and the provider
usage are separate fields.

`verify` re-checks each asset: the file is still there, re-opens as a
PNG at one of the sizes the vendor renders, and its shorter side meets
the manifest's `side_min` threshold. `preview` writes `<asset>.preview.json` for each still
(`preview = 1`, `kind = "image"`, `summary`, `name`, `prompt`, `seed`,
`width`, `height`), matching the image preview schema. `facet check` on the
produced piece passes. Vendor errors never echo the key, and the key
appears in no asset, preview, log or error.

The prompt is kept in the record next to the image (`<file>.facet.json`, under `provenance.params`), not inside the file: each saved PNG holds exactly the bytes the vendor returned. If that record is missing, unreadable or holds no prompt, `preview` still writes the preview, with an empty `prompt`. The record next to the image lists the model that made it, so facet's publishing counts the image as AI-generated (see the backend-owned models section of facet's adding-a-package guide).

## Bundled example

- `packages/byok-openai/examples/workbench.toml` — copy with
  `facet example byok-openai.generate`, then run it through facet.
