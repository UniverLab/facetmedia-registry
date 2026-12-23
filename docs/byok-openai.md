# byok-openai

> **Experimental.** This package is marked experimental until its owner has
> tested it with a real OpenAI key. Local models stay the default
> everywhere.

User-facing notes for the `byok-openai` package (`facet = "image"`,
provider `OpenAI`, version `0.2.0`): `byok-openai.generate` renders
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

## Cost and dry run

`facet run <piece> --dry-run` quotes the cost from `prices.toml` and the
inputs alone, with no credentials and no network call. The quote is
`n` times the per-image price for the model, quality and size, rounded
to six decimals, and it is always sent with the quality the request uses.
The dry run returns an `images` entry with `prompt`, `model`, `quality`,
`size`, `images` (count), `account = "(not set)"`, and `cost` (`model`,
`quality`, `size`, `units`, `unit`, `amount`, `currency`, `basis =
"estimate"`, `price_date`), plus group `warnings` naming the missing
secret fix when `FACET_SECRET_BYOK_OPENAI_API_KEY` is not set, noting
that the paid tier is billed to your own OpenAI account and local models
stay the default.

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
retry on its own. An OpenAI answer with HTTP 5xx says the same. Any other
HTTP error shows OpenAI's own error message, cut to 200 characters with
the key removed.

When OpenAI answers success but no still can be read from the answer, the
package saves the raw answer as `raw-answer.json` beside the piece, with
the key removed, and says the generation was probably charged and names
that file. Check the file before running again.

## Outputs

A real run saves `still-1.png`, `still-2.png` and so on beside the piece and answers the
receipt's `image` object: `provider`, `model`, `quality`, `size`,
`state = "generated"`, `files`, the `cost` the dry run quoted, and
`usage` as the response reports it (or none). `verify` checks that the
receipt's `model`, `quality`, `size` and `cost` match the inputs, refuses
a cost that claims to be provider-reported, and checks that every listed
file exists beside the receipt. `preview` writes `<receipt>.preview.json`
(`preview = 1`, `kind = "image"`, `summary`, `provider`, `model`,
`cost_estimate`, `images`) for the `image` viewer. Vendor errors never
echo the key, and the key appears in no receipt, preview, log or error.

## Bundled example

- `packages/byok-openai/examples/workbench.toml` — copy with
  `facet example byok-openai.generate` and dry-run with
  `facet run workbench.toml --dry-run`.
