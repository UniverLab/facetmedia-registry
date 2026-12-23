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

Setup: `facet auth login byok-openai` stores `byok-openai-api-key`.
`facet doctor generate --full` checks the key with a free models
listing and says whether it works, or what to fix.

A failed call is never silent about cost. A timeout, a dropped connection
or an HTTP 5xx says the generation may still have been charged, and the
package does not retry on its own. When OpenAI answers success but no
still can be read, the raw answer is saved as `raw-answer.json` beside the
piece, with the key removed, and the error says the generation was
probably charged.

The prompt is kept in the record next to the image (`<file>.facet.json`, under `provenance.params`), not inside the file: each saved PNG holds exactly the bytes the vendor returned. Until facet marks generated images in the publish record by itself, set the AI-generated notice by hand when publishing an image made with this package to a platform that asks for it.
