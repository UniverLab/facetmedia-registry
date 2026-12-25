# byok-google

> **Experimental.** This package is marked experimental until its owner has
> tested it with a real Google Gemini key. Local models stay the default
> everywhere.

User-facing notes for the `byok-google` package (`facet = "image"`,
provider `Google`, version `0.6.0`): `byok-google.generate` renders images
with a Gemini image model on your own Google key. The paid tier is billed
to your own Google account, not to facet. This package never replaces
`comfy.still` and is explicit per call, never a silent fallback.

Every image carries a SynthID watermark.

The adapter uses Python 3.12 stdlib HTTPS only (no vendor SDK), licensed
**MIT**, targeting Linux (`gpu = false`, `ram_gb = 1`, `disk_gb = 0.2`,
`exclusive = false`). Vendor documentation links are recorded in
`packages/byok-google/skill/references/sources.md`.

## Models and prices

Prices are per image in USD, with price date 2026-12-24, taken from each
model's page on ai.google.dev/gemini-api/docs/models and stored in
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
| `references` | array of paths | 0 to 14 PNG or JPEG files, read by signature, resolved relative to the piece; 12 at most with `edit` | none (no reference sent) |
| `aspect-ratio` | enum | per model, see Controls below | model default |
| `background` | enum | `auto`, `transparent`, `opaque`; `gemini-nano-banana-3` only | model default |
| `edit` | object | `base-image` and `mask`, both PNG paths of the same size; `gemini-nano-banana-3` only | none (no edit) |
| `thinking-level` | enum | `minimal`, `medium`, `high`, per model, see Controls below | model default |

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

### Controls

The five optional inputs above are all unset by default. A piece that sets
none of them sends the same request as before and quotes the same amount.

- `references`: sent after the prompt, in the order given. Up to 14 images
  in total, counting references, base image and mask together.
- `aspect-ratio`: `gemini-nano-banana-3`, `gemini-nano-banana-2.1` and
  `gemini-3.1-flash-image` take 1:1, 1:4, 1:8, 2:3, 3:2, 3:4, 4:1, 4:3,
  4:5, 5:4, 8:1, 9:16, 16:9, 21:9. `gemini-3.1-flash-lite-image` takes
  1:1, 2:3, 3:2, 3:4, 4:3, 4:5, 5:4, 9:16, 16:9, 21:9.
- `background`: only `gemini-nano-banana-3`.
- `edit`: only `gemini-nano-banana-3`. The base image needs at least 512
  pixels on each side and no side ratio above 8:1. White mask pixels
  (above 127) are the area the model may change. The base image and the
  mask must be the same width and height.
- `thinking-level`: `gemini-nano-banana-3` and `gemini-nano-banana-2.1`
  take `minimal`, `medium`, `high`; `gemini-3.1-flash-image` and
  `gemini-3.1-flash-lite-image` take `minimal` and `high`.

Reference images, the base image and the mask leave the computer and go to
Google, so send only images you have the right to send. Each image sent
counts as 1,120 input tokens in the quote. A value the model does not
support, a file that is not PNG or JPEG, or a limit exceeded is refused
before anything is sent, and the refusal names the model and what it allows.
The record keeps the SHA-256 of each image, never its path or bytes.

## Cost

The cost is the per-image price for the model and size, from the price
table `prices.toml` in the package. Read it there before you run: each
image bills to your own Google account, and facet never sees the charge.
With reference images or an edit, the estimate adds the input images at
1,120 tokens each, priced per million input tokens from `prices.toml`; the
quote then says that text input and thinking tokens are billed on top.
With no images the estimate is the per-image price alone.
The run records that price as an estimate (`basis = "estimate"`, with the
price date); it is never labelled as provider-reported.

Before a run, `facet run byok-google.generate <piece> --dry-run` quotes the estimated cost with no key stored, no network call and no file written. A real run asks you to confirm that quote on a terminal; `--yes` confirms it without asking, and the run prints the line `quote: <amount> USD (...)` before Google is called. Without a terminal and without `--yes`, the run exits 11 and Google is never called. A second run into the same folder is refused before Google is called.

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
retry on its own. A Google answer with HTTP 5xx says the same. An HTTP 4xx
refusal is one line on stderr, `refused: <what happened, and what to do>
(vendor said: <Google's message>)`, and exits 1: no image and no receipt.
The cases are told apart: no free tier for the model, the daily quota used
up, no credit, too many requests (other 429, with the `Retry-After` seconds,
60 when absent), and a refused key (401 or 403). The vendor message is cut to
200 characters with the key removed, and no run of six characters of the key
is shown.

When Google answers success but no image can be read from the answer, the
package saves the raw answer as `raw-answer.json` beside the piece, with
the key removed, and says the generation was probably charged and names
that file. Check the file before running again.

## Outputs

A real run saves `image-1.png` beside the piece and returns it as one
entry in the run's `assets` list, a regular image asset: `file`, `name`,
`kind = "image"`, `mime = "image/png"`, `properties` (the pixel `width`
and `height` measured from the file, and `format = "PNG"`) and `params`:
`provider`, `model`, `size`, `state = "generated"`, `cost` (the estimate
from `prices.toml`, with its basis and price date), and `usage` as the
response reports it, only when it reports any. The cost estimate and the
provider usage are separate fields.

The record also keeps the controls you used, and only those: `references`
(the SHA-256 of each reference file, in order), `edit` (the SHA-256 of
`base_image` and of `mask`), `aspect_ratio`, `background` and
`thinking_level`. File paths and image bytes are never recorded.

`verify` re-checks each asset: the file is still there, re-opens as a
PNG, and its shorter side meets the manifest's `side_min` threshold.
`preview` writes `<asset>.preview.json`
for each asset (`preview = 1`, `kind = "image"`, `summary`, `name`, `prompt`,
`seed`, `width`, `height`), matching the image preview schema. `facet check`
on the produced piece passes. Vendor errors never echo the key, and the key
appears in no asset, preview, log or error.

The prompt is kept in the record next to the image (`<file>.facet.json`, under `provenance.params`), not inside the file: the saved PNG holds exactly the bytes the vendor returned. If that record is missing, unreadable or holds no prompt, `preview` still writes the preview, with an empty `prompt`. The record next to the image lists the model that made it, so facet's publishing counts the image as AI-generated (see the backend-owned models section of facet's adding-a-package guide).

## Bundled example

- `packages/byok-google/examples/workbench.toml`: copy with
  `facet example byok-google.generate`, then run it through facet.
