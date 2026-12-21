# stock

Licensed stock video and images from the Pexels and Pixabay catalogues:
`facet run stock.search` lists hits with provider, id, page and file URLs,
dimensions or duration, and the license of each hit, and `facet run
stock.fetch` downloads the chosen file and writes `<asset>.facet.json`
beside it with sha256, provenance (provider, remote id, page URL,
capability) and license (SPDX id, commercial use, accepted-by). Long videos
use it for B-roll without losing provenance.

## Capabilities and pieces

`stock.search` — search both catalogues, Pexels hits first:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `query` | string | yes | — | The search terms, for example the B-roll subject |
| `kind` | string | no | `video` | `video`, `image` or `audio`; neither provider API serves audio, so audio searches return no hits |
| `orientation` | string | no | — | `landscape`, `portrait` or `square`; square searches every Pixabay orientation |
| `page` | integer | no | `1` | 1-based results page, one page per provider |
| `commercial` | boolean | no | `false` | Refuse hits whose license forbids commercial use, naming the license |

`run` answers `results` (each with `provider`, `id`, `page_url`,
`file_url`, `proxy_url`, `width`/`height` or `duration`, and `license`)
plus `count`. `proxy_url` is the lightweight file for the edit bench —
the richest MP4 at most 720p, else the smallest, or the sample image —
while `file_url` stays the heavy file the final render resolves to.
The orientation passes through to Pexels as-is and maps to Pixabay's
`horizontal`/`vertical` vocabulary for images; Pixabay video search takes
no orientation, so it is unfiltered there.

`stock.fetch` — download one chosen file:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `provider` | string | yes | — | `pexels` or `pixabay` |
| `remote-id` | string | yes | — | The provider's id, copied from the search hit |
| `url` | string | yes | — | The file URL, copied from the search hit |
| `page-url` | string | no | file URL | The provider page to credit; copy it from the search hit, it defaults to the file URL when the fetch skips search |
| `commercial` | boolean | no | `false` | Refuse the file when its license forbids commercial use, naming the license |
| `accepted-by` | string | yes | — | Who accepted the license for this fetch |

`run` writes the file into the output directory and `<asset>.facet.json`
beside it: `sha256` of the bytes, `provenance` with `provider`,
`remote_id`, `page_url` and `capability`, `license` with `spdx`,
`commercial_use`, `redistribution`, `modification` and `accepted_by`, and
`created`. `verify` re-reads each asset's record, checks the shape and the
sha256, then contrasts the piece's use — `commercial`, `network`,
`modify`, all strict booleans defaulting to `false` — against the license
in each ficha: an asset whose license forbids the use, or with no ficha or
no usable license, blocks the piece with the asset and the restriction
named. An all-pass verify writes `prepublish-receipt.json` into the piece
directory with the use, the checks and the time, as the audit trail. The
commercial flag fails closed: a file URL on no host the provider licenses
carries the unknown license, which forbids commercial use, so
`commercial = true` refuses it naming `LicenseRef-Stock-Unknown-License`.

`stock.proxy` — download a lightweight editing proxy:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `provider` | string | yes | — | `pexels` or `pixabay` |
| `remote-id` | string | yes | — | The provider's id, copied from the search hit |
| `url` | string | yes | — | The lightweight file URL, copied from the hit's `proxy_url` |
| `heavy-url` | string | no | `""` | The heavy file URL, copied from the hit's `file_url`; recorded in the ficha for the final render |
| `page-url` | string | no | file URL | The provider page to credit; copy it from the search hit |
| `commercial` | boolean | no | `false` | Refuse the file when its license forbids commercial use, naming the license |
| `accepted-by` | string | yes | — | Who accepted the license for this proxy |

`run` writes `<stem>.proxy.<ext>` into the output directory and
`<proxy>.facet.json` beside it: `sha256` of the proxy bytes, `provenance`
with `provider`, `remote_id`, `page_url`, `capability = "stock.proxy"` and
`heavy_url`, `license` with the same shape as a fetch ficha, and
`proxy = true`. The licence check is the same fail-closed one as the
fetch, and `verify` re-checks the proxy record the same way. The heavy
file itself is only downloaded at the final render, which resolves each
proxy through its ficha and fails when the heavy is missing or its
origin (`provider`, `remote_id`) differs — the comparison is of origin,
never of bytes, because the proxy is lightweight by definition.

## Keys and authentication

The agent never handles a secret: it never asks the user to paste one
into the conversation, and it never runs `facet secret set` with a value.
Both catalogue keys live in the secrets store; search needs both,
fetch needs only its provider's. A missing key fails naming its variable
(`FACET_SECRET_PEXELS_API_KEY`, `FACET_SECRET_PIXABAY_API_KEY`): the user
stores each one in their own terminal with `facet secret set stock
pexels-api-key` and `facet secret set stock pixabay-api-key`, reading the
value from a hidden prompt, then confirms with `facet doctor stock
--full`, which asks both catalogues for one hit.
