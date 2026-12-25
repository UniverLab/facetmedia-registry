# byok-google

> **Experimental.** This package is marked experimental until its owner has
> tested it with a real Google Gemini key. Local models stay the default.

Paid images with your own Google key: `facet run byok-google.generate`
renders one image with a Gemini image model on the key you store. The paid
tier is billed to your own Google account, not to facet. The cost is quoted
before anything is spent. Every image carries a SynthID watermark.

| Model | Default | Sizes | USD per image |
| --- | --- | --- | --- |
| `gemini-nano-banana-3` | yes | 1K, 2K, 4K, 8K | 0.0336, 0.0504, 0.113, 0.3402 |
| `gemini-nano-banana-2.1` | no | 1K, 2K, 4K | 0.0336, 0.0504, 0.113 |
| `gemini-3.1-flash-lite-image` | no | 1K | 0.0336 |
| `gemini-3.1-flash-image` | no | 0.5K, 1K, 2K, 4K | 0.045, 0.067, 0.101, 0.151 |

Prices are per image, price date 2026-12-24, read from each model's page on
ai.google.dev/gemini-api/docs/models. The price table is `prices.toml`.

Before a run, `facet run byok-google.generate <piece> --dry-run` quotes the estimated cost with no key stored, no network call and no file written. A real run asks you to confirm that quote on a terminal; `--yes` confirms it without asking, and the run prints the line `quote: <amount> USD (...)` before Google is called. Without a terminal and without `--yes`, the run exits 11 and Google is never called. A second run into the same folder is refused before Google is called. The record names the model, so the publish counts each image as AI-generated.

Setup: `facet auth login byok-google` stores `byok-google-api-key`.
`facet doctor generate --full` checks the key with a free models listing
and says whether it works, or what to fix.

A failed call is never silent about cost. A timeout, a dropped connection
or an HTTP 5xx says the generation may still have been charged, and the
package does not retry on its own. When Google answers success but no
image can be read, the raw answer is saved as `raw-answer.json` beside the
piece, with the key removed, and the error says the generation was
probably charged.

The prompt is kept in the record next to the image (`<file>.facet.json`, under `provenance.params`), not inside the file: the saved PNG holds exactly the bytes the vendor returned. The record next to the image lists the model that made it, so facet's publishing counts the image as AI-generated (see the backend-owned models section of facet's adding-a-package guide).

## Controls

Five optional inputs. Each one is unset by default; a piece that sets none sends the request it always sent and quotes the same amount.

- `references`: up to 14 PNG or JPEG files, sent after the prompt in the given order (up to 12 when `edit` is set). The runner reads each file's signature, not its extension.
- `aspect-ratio`: the output shape. `gemini-nano-banana-3`, `gemini-nano-banana-2.1` and `gemini-3.1-flash-image` take 1:1, 1:4, 1:8, 2:3, 3:2, 3:4, 4:1, 4:3, 4:5, 5:4, 8:1, 9:16, 16:9, 21:9. `gemini-3.1-flash-lite-image` takes 1:1, 2:3, 3:2, 3:4, 4:3, 4:5, 5:4, 9:16, 16:9, 21:9.
- `background`: `auto`, `transparent` or `opaque`. Only `gemini-nano-banana-3` takes it.
- `edit`: an object with `base-image` and `mask`, both PNG files of the same width and height. Only `gemini-nano-banana-3` takes it. The base image is at least 512 pixels on each side, with no side ratio above 8:1. White mask pixels (above 127) are the area the model may change.
- `thinking-level`: `minimal`, `medium` or `high`. `gemini-nano-banana-3` and `gemini-nano-banana-2.1` take all three; `gemini-3.1-flash-image` and `gemini-3.1-flash-lite-image` take `minimal` and `high`.

Every image sent (each reference, the base image and the mask) counts as 1,120 input tokens in the quote, at the model's input rate in `prices.toml`, and the quote's basis says so. The limits are 14 images in total and 14,000,000 bytes of images in total. A refusal names the model and what it allows, and comes before any call, spend or key read.

Reference images, the base image and the mask leave the computer and go to Google. Send only images the person has the right to send.

## Changelog

- 0.6.0: optional controls: reference images, aspect ratio, background, an edit with a base image and a mask, and thinking level.
- 0.5.0: HTTP 4xx refusals say what happened and what to do, on one line.
