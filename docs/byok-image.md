# byok-image

User-facing notes for the `byok-image` package (`facet = "image"`,
provider `OpenAI`, version `0.1.0`): `byok-image.generate` renders
stills with a paid image model on your own API key. Local models stay
the default everywhere — this package never replaces `comfy.still` and
is explicit per call, never a silent fallback.

The adapter uses Python 3.12 stdlib HTTPS only (no vendor SDK),
licensed **MIT**, targeting Linux (`gpu = false`, `ram_gb = 1`,
`disk_gb = 0.2`, `exclusive = false`). Vendor documentation and data
retention links are recorded in
`packages/byok-image/skill/references/sources.md`.

## Inputs

| Input | Type | Bounds / values | Default when omitted |
| --- | --- | --- | --- |
| `prompt` | string | the scene to render | — (required) |
| `model` | enum | `gpt-image-1` | `gpt-image-1` |
| `size` | enum | `1024x1024`, `1536x1024`, `1024x1536` | `1024x1024` |
| `n` | integer | 1 to 4 | `1` |

Example piece fragment:

```toml
capability = "byok-image.generate"

[inputs]
prompt = "A workbench vice in cast aluminium, three-quarter view, soft daylight."
model = "gpt-image-1"
size = "1024x1024"
n = 1
```

## Cost and dry run

The adapter declares its estimates in USD and `facet run <piece>
--dry-run` quotes them from the inputs alone, with no credentials and
no network call: `gpt-image-1` bills $0.02 per still, so the estimate
is `round(n × 0.02, 4)`. The vendor bills your key; facet never sees
the charge.

The dry run returns an `images` entry with `prompt`, `model`, `size`,
`images` (count), `account = "(not set)"`, and `cost` (`model`,
`units`, `unit`, `amount`, `currency`), plus group `warnings` naming
the missing secret fix when `FACET_SECRET_BYOK_IMAGE_API_KEY` is not
set, noting that local models stay the default, and confirming no
network call or key read occurred.

## Authentication and diagnostics

The agent never handles a secret. Connect interactively with
`facet auth login byok-image`, which stores `byok-image-api-key` (or in
a non-interactive shell, run `facet secret set byok-image
byok-image-api-key` yourself in your own terminal).

The key is read via `secret("byok-image-api-key")` only in `run` and
`doctor --full`, and travels only in the HTTPS `Authorization: Bearer`
header to `https://api.openai.com/v1/images/generations` (and
`https://api.openai.com/v1/models` during `doctor --full`). Missing
keys fail closed and name `facet auth login byok-image`.

Check setup with `facet doctor generate` (`quick` depth checks `imports`
and whether `FACET_SECRET_BYOK_IMAGE_API_KEY` is present without reading
its value) and `facet doctor generate --full` (sends a non-billing
`GET` to `https://api.openai.com/v1/models`).

## Outputs

A real run saves `still-1.png` and on beside the piece and answers the
receipt's `image` object: `provider`, `model`, `state = "generated"`,
`files`, and the `cost` the dry run quoted. `verify` checks that the
receipt's `model` and `cost` match the inputs and that every listed
file exists beside the receipt. `preview` writes `<receipt>.preview.json` (`preview = 1`,
`kind = "image"`, `summary`, `provider`, `model`, `cost_estimate`,
`images`) for the `image` viewer. Vendor errors never echo the key,
and the key appears in no receipt, preview, log, or error.

## Bundled example

- `packages/byok-image/examples/workbench.toml` — copy with
  `facet example byok-image.generate` and dry-run with
  `facet run workbench.toml --dry-run`.
