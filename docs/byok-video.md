# byok-video

User-facing notes for the `byok-video` package (`facet = "video"`,
provider `ByteDance Seedance`, version `0.1.0`): `byok-video.clip`
renders a short clip with a paid Seedance model on your own API key. It
is new, not a replacement: video has no local generative default —
`hyperframes` and `shorts` assemble, they do not generate.

The adapter uses Python 3.12 stdlib HTTPS only (no vendor SDK),
licensed **MIT**, targeting Linux (`gpu = false`, `ram_gb = 1`,
`disk_gb = 0.2`, `exclusive = false`). Vendor documentation and data
retention links are recorded in
`packages/byok-video/skill/references/sources.md`.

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

## Cost and dry run

The adapter declares its estimates in USD and `facet run <piece>
--dry-run` quotes them from the duration alone, with no credentials and
no network call: `seedance-1-0-pro` bills $0.10 per second, so the
estimate is `round(duration-seconds × 0.10, 4)`. The vendor bills your
key; facet never sees the charge.

The dry run returns a `videos` entry with `prompt`, `model`, `seconds`,
`account = "(not set)"`, and `cost` (`model`, `units`, `unit`,
`amount`, `currency`), plus group `warnings` naming the missing secret
fix when `FACET_SECRET_BYOK_VIDEO_API_KEY` is not set, noting that this
is never a local default, and confirming no network call or key read
occurred.

## Authentication and diagnostics

The agent never handles a secret. Connect interactively with
`facet auth login byok-video`, which stores `byok-video-api-key` (or in
a non-interactive shell, run `facet secret set byok-video
byok-video-api-key` yourself in your own terminal).

The key is read via `secret("byok-video-api-key")` only in `run` and
`doctor --full`, and travels only in the HTTPS `Authorization: Bearer`
header to `https://api.seedance.ai/v1/clips` (and
`https://api.seedance.ai/v1/user` during `doctor --full`). The
subsequent download of the vendor-returned `clip_url` carries no
`Authorization` header, so the key is never sent to third-party storage.
Missing keys fail closed and name `facet auth login byok-video`.

Check setup with `facet doctor clip` (`quick` depth checks `imports`
and whether `FACET_SECRET_BYOK_VIDEO_API_KEY` is present without reading
its value) and `facet doctor clip --full` (sends a non-billing `GET` to
`https://api.seedance.ai/v1/user`).

## Outputs

A real run saves `clip.mp4` beside the piece and answers the receipt's
`video` object: `provider`, `model`, `state = "generated"`, `files`,
and the `cost` the dry run quoted. `verify` checks that the receipt's
`model` and `cost` match the inputs and that the file exists beside the
receipt. `preview` writes `<receipt>.preview.json` (`preview = 1`,
`kind = "video"`, `summary`, `provider`, `model`, `cost_estimate`,
`videos`) for the `video` viewer. Vendor errors never echo the key,
and the key appears in no receipt, preview, log, or error.

## Bundled example

- `packages/byok-video/examples/vice.toml` — copy with
  `facet example byok-video.clip` and dry-run with
  `facet run vice.toml --dry-run`.
