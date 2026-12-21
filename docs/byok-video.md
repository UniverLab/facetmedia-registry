# byok-video

User-facing notes for the `byok-video` package: `byok-video.clip`
renders a short clip with a paid Seedance model on your own API key. It
is new, not a replacement: video has no local generative default —
`hyperframes` and `shorts` assemble, they do not generate.

## Inputs

| Input | Type | Bounds / values | Default when omitted |
| --- | --- | --- | --- |
| `prompt` | string | the shot to render | — (required) |
| `model` | enum | `seedance-1-0-pro` | `seedance-1-0-pro` |
| `duration-seconds` | integer | 2 to 12 | `5` |

Example piece fragment:

```toml
capability = "byok-video.clip"

[inputs]
prompt = "A vice jaw closing on a brass rod, macro, slow push-in."
model = "seedance-1-0-pro"
duration-seconds = 5
```

## Cost

The adapter declares its estimates in USD and the dry run quotes them
from the duration alone, with no credentials: `seedance-1-0-pro` bills
$0.10 per second, so the estimate is `duration-seconds × $0.10`. The
vendor bills your key; facet never sees the charge.

## Authentication

The agent never handles a secret. Connect with `facet auth login
byok-video`, which stores `byok-video-api-key`; confirm with `facet
doctor clip --full`.

## Outputs

A real run saves `clip.mp4` beside the piece and answers the receipt's
`video` object: provider, model, state `generated`, the file, and the
cost the dry run quoted. `verify` checks the file exists and the model
and cost match the inputs; `preview` writes the preview with the file,
the model and the cost estimate. The key appears in none of them.
