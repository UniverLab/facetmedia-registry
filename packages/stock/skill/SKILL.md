---
name: stock
description: Search licensed stock video and images from Pexels and Pixabay, then fetch chosen files with the license recorded in each asset record.
---
# stock

`stock.search` searches the Pexels and Pixabay catalogues for licensed
video and images, and `stock.fetch` downloads the chosen file and writes
`<asset>.facet.json` beside it with sha256, provenance and license. It is
how long videos get B-roll without losing provenance: every fetched asset
carries its provider, remote id, page URL and SPDX license id.

## When to use

- When a piece needs licensed stock footage or stills — B-roll for a long
  video, a plate, a texture — with the license recorded, not just the
  pixels.
- When the license must allow commercial use: set `commercial = true` and
  the runner refuses forbidden hits naming the license instead of
  downloading them.
- When a dry run must come first: `facet run <piece> --dry-run` shows the
  query or the file to fetch and names the missing keys, and sends no
  network call. The dry run needs no credentials.
- When anything else is asked for, leave this package alone: it only
  searches two catalogues and downloads files. It never edits, remixes or
  re-encodes (video-ops and ffmpeg own that), and it never touches
  generation providers.

## Pieces

Search first, then fetch the hit you keep:

```toml
capability = "stock.search"

[inputs]
query = "harbour at dawn"
kind = "video"
orientation = "landscape"
page = 1
commercial = true
```

`query` is required; `kind` is `video`, `image` or `audio` (neither
provider API serves audio, so audio searches return no hits).
`orientation` is `landscape`, `portrait` or `square`. `run` answers
`results` — each with `provider`, `id`, `page_url`, `file_url`,
`width`/`height` or `duration`, and `license` — plus `count`.

```toml
capability = "stock.fetch"

[inputs]
provider = "pexels"
remote-id = "3129671"
url = "https://videos.pexels.com/video-files/3129671/3129671-hd_1920_1080_25fps.mp4"
page-url = "https://www.pexels.com/video/3129671/"
commercial = true
accepted-by = "jheison"
```

`provider`, `remote-id`, `url` and `accepted-by` are required: copy the
first three from the search hit, and name who accepted the license in the
fourth. `page-url` defaults to the file URL when the fetch skips search.
`run` writes the file and `<asset>.facet.json` with `sha256`,
`provenance` (provider, remote id, page URL, capability) and `license`
(SPDX id, commercial use, accepted-by).

`stock.proxy` downloads the lightweight edit file instead of the heavy
one — 720p video, sample image — and writes `<stem>.proxy.<ext>` with
`<proxy>.facet.json` carrying the intact license plus the heavy URL:

```toml
capability = "stock.proxy"

[inputs]
provider = "pexels"
remote-id = "3129671"
url = "https://videos.pexels.com/video-files/3129671/3129671-sd_960_540_25fps.mp4"
heavy-url = "https://videos.pexels.com/video-files/3129671/3129671-hd_1920_1080_25fps.mp4"
page-url = "https://www.pexels.com/video/3129671/"
commercial = true
accepted-by = "jheison"
```

Copy `url` from the hit's `proxy_url` and `heavy-url` from the same
hit's `file_url`. Every search hit carries both URLs: `file_url` is the
heavy file for the final render, `proxy_url` the light file for editing.
The proxy ficha records `capability = "stock.proxy"`, `heavy_url` and
`proxy = true` with the same license shape as a fetch. Only download the
heavy file at the final render: it resolves each proxy through its ficha
and fails when the heavy is missing or its origin differs.

The bundled `examples/search.toml` and `examples/fetch.toml` are the same
shape with dummy ids; dry-run them with
`facet run search.toml --dry-run`.

## Authentication

The agent never handles a secret: it never asks the user to paste one
into the conversation, and it never runs `facet secret set` with a
value. Both catalogue keys live in the secrets store — search needs both,
fetch needs only its provider's — and a missing key fails naming its
variable. The user stores each one in their own terminal, one command
each, each reading the value from a hidden prompt:

- `facet secret set stock pexels-api-key` (the key from the Pexels
  account settings)
- `facet secret set stock pixabay-api-key` (the key from the Pixabay
  account settings)

The user confirms with `facet doctor stock --full`: it asks both
catalogues for one hit and reports the count, or why they fail.

Usual failures: `pexels-api-key is not stored` or
`pixabay-api-key is not stored` means that command was skipped;
`commercial use refused` with a license name means the hit's license
forbids commercial use — pick another hit rather than retrying.

## Judging the result

A search answer is `results` plus `count`: check each hit's `license`
before fetching, and prefer the richest `file_url` the catalogue offers.
A fetch answer is the asset plus its record: the record's `sha256` must
match the file (that is what `verify` re-checks), `provenance.page_url`
should be the catalogue page rather than the file URL, and
`license.accepted_by` must name who accepted it. Before publishing, run
`verify` with the piece's use (`commercial`, `network`, `modify`, all
defaulting to `false`): it contrasts each asset against its ficha, blocks
the piece naming the asset and the restriction when a license forbids the
use or no ficha covers it, and on an all-pass run writes
`prepublish-receipt.json` into the piece directory as the audit trail.

`preview` is not part of this package: judge the pixels with the video or
image facet's own preview after the fetch lands.

## Pitfalls

- **Copy the hit, don't invent URLs.** The `remote-id`, `url` and
  `page-url` come from the search answer; a hand-built URL fails closed
  to the unknown license when `commercial` is true.
- **Audio searches return no hits.** Neither provider API serves audio:
  an empty `results` for `kind = "audio"` is the catalogue, not an
  error.
- **Square is approximate on Pixabay.** Square maps to every orientation
  in Pixabay image search and is unfiltered in Pixabay video search, so
  filter the hits yourself when the frame shape matters.
- **Re-fetching rewrites the record.** A fetch that already wrote
  `<asset>.facet.json` replaces it with the fresh bytes, sha256 and
  time; `verify` judges whatever is on disk, so re-fetch before
  verifying when the catalogue may have changed the file.

Sources for these rules, with their licences, are in
`skill/references/sources.md`.
