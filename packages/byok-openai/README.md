# byok-openai

> **Experimental.** This package is marked experimental until its owner has
> tested it with a real OpenAI key. Local models stay the default.

Paid stills with your own OpenAI key: `facet run byok-openai.generate`
renders one to four stills with a GPT Image model on the key you store.
The paid tier is billed to your own OpenAI account, not to facet. The
cost is quoted before anything is spent.

| Model | Default | Quality (default `medium`) | 1024x1024 | 1024x1536 or 1536x1024 |
| --- | --- | --- | --- | --- |
| `gpt-image-2.5-flare` | yes | low / medium / high / xhigh / max | 0.00588 / 0.01317 / 0.05268 / 0.09366 / 0.21072 USD | 0.00474 / 0.01029 / 0.04116 / 0.07377 / 0.16464 USD |
| `gpt-image-2.5-sunburst` | no | same as above | same as above | same as above |

Prices are per image, read 2026-12-23 from the OpenAI image guide
(Calculating costs). Token rates (text input 5, image input 8, output
30 USD per million) are read the same day from the OpenAI pricing page
and billed on top; the run reports the token usage the response
states. The price table is `prices.toml`.

Before a run, `facet run byok-openai.generate <piece> --dry-run` quotes the estimated cost with no key stored, no network call and no file written. A real run asks you to confirm that quote on a terminal; `--yes` confirms it without asking, and the run prints the line `quote: <amount> USD (...)` before OpenAI is called. Without a terminal and without `--yes`, the run exits 11 and OpenAI is never called. A second run into the same folder is refused before OpenAI is called. The record names the model, so the publish counts each still as AI-generated.

Setup: `facet auth login byok-openai` stores `byok-openai-api-key`.
`facet doctor generate --full` checks the key with a free models
listing and says whether it works, or what to fix.

A failed call is never silent about cost. A timeout, a dropped connection
or an HTTP 5xx says the generation may still have been charged, and the
package does not retry on its own. When OpenAI answers success but no
still can be read, the raw answer is saved as `raw-answer.json` beside the
piece, with the key removed, and the error says the generation was
probably charged.

The prompt is kept in the record next to the image (`<file>.facet.json`, under `provenance.params`), not inside the file: each saved PNG holds exactly the bytes the vendor returned. The record next to the image lists the model that made it, so facet's publishing counts the image as AI-generated (see the backend-owned models section of facet's adding-a-package guide).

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

## Changelog

- 0.7.0: optional reference images, a mask and a background for OpenAI images, with the input-image cost stated and not estimated.
- 0.6.0: HTTP 4xx refusals say what happened and what to do, on one line.
