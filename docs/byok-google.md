# byok-google

> **Experimental.** This package is marked experimental until its owner has
> tested it with a real Google Gemini key. Local models stay the default
> everywhere.

User-facing notes for the `byok-google` package (`facet = "image"`,
provider `Google`, version `0.1.0`): `byok-google.generate` renders images
with a Gemini image model on your own Google key. The paid tier is billed
to your own Google account, not to facet. This package never replaces
`comfy.still` and is explicit per call, never a silent fallback.

Every image carries a SynthID watermark.

The adapter uses Python 3.12 stdlib HTTPS only (no vendor SDK), licensed
**MIT**, targeting Linux (`gpu = false`, `ram_gb = 1`, `disk_gb = 0.2`,
`exclusive = false`). Vendor documentation links are recorded in
`packages/byok-google/skill/references/sources.md`.

## Models and prices

Prices are per image in USD, read 2026-12-23 from each model's page on
ai.google.dev/gemini-api/docs/models and stored in
`packages/byok-google/prices.toml`.

| Model | Default | Size | USD per image |
| --- | --- | --- | --- |
| `gemini-nano-banana-3` | yes | 1K / 2K / 4K / 8K | 0.0336 / 0.0504 / 0.113 / 0.3402 |
| `gemini-nano-banana-2.1` | no | 1K / 2K / 4K | 0.0336 / 0.0504 / 0.113 |
| `gemini-3.1-flash-lite-image` | no | 1K | 0.0336 |
| `gemini-3.1-flash-image` | no | 0.5K / 1K / 2K / 4K | 0.045 / 0.067 / 0.101 / 0.151 |

## Inputs

| Input | Type | Bounds / values | Default when omitted |
| --- | --- | --- | --- |
| `prompt` | string | the scene to render | — (required) |
| `model` | enum | the four models above | `gemini-nano-banana-3` |
| `size` | enum | `0.5K`, `1K`, `2K`, `4K`, `8K` | `1K` |

A size the chosen model does not offer is refused before anything is sent:
`gemini-3.1-flash-image` has no 8K, and `gemini-3.1-flash-lite-image`
renders 1K only.

Example piece fragment:

```toml
capability = "byok-google.generate"

[inputs]
prompt = "A workbench vice in cast aluminium, three-quarter view, soft daylight."
model = "gemini-nano-banana-3"
size = "1K"
```

## Cost and dry run

`facet run <piece> --dry-run` quotes the cost from `prices.toml` and the
inputs alone, with no credentials and no network call. The quote is the
per-image price for the model and size. The dry run returns an `images`
entry with `prompt`, `model`, `size`, `images` (count), `account =
"(not set)"`, and `cost` (`model`, `size`, `units`, `unit`, `amount`,
`currency`, `basis = "estimate"`, `price_date`), plus group `warnings`
naming the missing secret fix when `FACET_SECRET_BYOK_GOOGLE_API_KEY` is
not set, noting that the paid tier is billed to your own Google account
and local models stay the default.

## Authentication and diagnostics

The agent never handles a secret. Connect interactively with
`facet auth login byok-google`, which stores `byok-google-api-key` (or in
a non-interactive shell, run `facet secret set byok-google
byok-google-api-key` yourself in your own terminal).

Sign-in steps, in order: open Google AI Studio and use Create API key
(new keys are authorization keys; an unrestricted standard key is
rejected); set up billing under Set up billing (a prepaid balance with a
minimum of about 5 USD; when the balance reaches zero, all keys on the account
stop); set a Monthly spend cap under Spend, Edit spend cap (an
experimental per-project cap that can overrun for about ten minutes).
Sources: the Google Gemini API key and billing pages, read 2026-12-23.

The key is read via `secret("byok-google-api-key")` only in `run` and
`doctor --full`, and travels only in the HTTPS `x-goog-api-key` header to
`https://generativelanguage.googleapis.com/v1beta/interactions` (and to
`https://generativelanguage.googleapis.com/v1beta/models` during
`doctor --full`). The key is never placed in a URL. Missing keys fail
closed and name `facet auth login byok-google`.

Check setup with `facet doctor generate` (`quick` depth checks `imports`
and whether the key is stored, without reading its value) and
`facet doctor generate --full` (sends a free `GET` to the models listing,
which generates nothing). The full check names one outcome in plain
words: the key works; the key is wrong or revoked; billing is missing; the
key is rejected; or the spend cap or quota is reached. Each outcome names
its fix. The key is never printed or stored outside the secret store.

## Timeouts and retries

Every network call has a timeout: 300 seconds for a generation, 30
seconds for the key check. A generation is attempted once. When the
connection drops or times out after the request was sent, the error says
the generation may still have been charged, and the package does not
retry on its own. A Google answer with HTTP 5xx says the same. Any other
HTTP error shows Google's own error message, cut to 200 characters with
the key removed.

When Google answers success but no image can be read from the answer, the
package saves the raw answer as `raw-answer.json` beside the piece, with
the key removed, and says the generation was probably charged and names
that file. Check the file before running again.

## Outputs

A real run saves `image-1.png` beside the piece and answers the receipt's
`image` object: `provider`, `model`, `size`, `state = "generated"`,
`files`, the `cost` the dry run quoted, and `usage` as the response
reports it (or none). `verify` checks that the receipt's `model`, `size`
and `cost` match the inputs, refuses a cost that claims to be
provider-reported, and checks that every listed file exists beside the
receipt. `preview` writes `<receipt>.preview.json` (`preview = 1`, `kind =
"image"`, `summary`, `provider`, `model`, `cost_estimate`, `images`) for
the `image` viewer. Vendor errors never echo the key, and the key appears
in no receipt, preview, log or error.

## Bundled example

- `packages/byok-google/examples/workbench.toml`: copy with
  `facet example byok-google.generate` and dry-run with
  `facet run workbench.toml --dry-run`.
