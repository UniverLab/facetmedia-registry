# byok-image

User-facing notes for the `byok-image` package: `byok-image.generate`
renders stills with a paid image model on your own API key. Local
models stay the default everywhere; this package is explicit per call,
never a silent fallback.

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

## Cost

The adapter declares its estimates in USD and the dry run quotes them
from the inputs alone, with no credentials: `gpt-image-1` bills $0.02
per still, so the estimate is `n × $0.02`. The vendor bills your key;
facet never sees the charge.

## Authentication

The agent never handles a secret. Connect with `facet auth login
byok-image`, which stores `byok-image-api-key`; confirm with `facet
doctor generate --full`.

## Outputs

A real run saves `still-1.png` and on beside the piece and answers the
receipt's `image` object: provider, model, state `generated`, the files,
and the cost the dry run quoted. `verify` checks every file exists and
the model and cost match the inputs; `preview` writes the preview with
the files, the model and the cost estimate. The key appears in none of
them.
