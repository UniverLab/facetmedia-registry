# x

User-facing notes for the `x` package (`0.3.0`), focusing on the `x.repost` capability alongside `x.post`. Both capabilities run through the X API v2 with the same four stored secrets (`client-id`, `client-secret`, `access-token`, `refresh-token`), show the cost before sending, and read the published post back.

## Repost and quote (`x.repost`)

`x.repost` (kind `post`, outward) reposts a single post plainly or as a quote carrying a comment:

| Input | Type | Required | Notes |
| --- | --- | --- | --- |
| `target` | string | yes | Bare numeric post id, or an `http(s)` URL on `x.com` / `twitter.com` (optional `www.` or `mobile.`) matching `/<user>/status/<id>`, `/i/status/<id>`, or `/i/web/status/<id>` (optional trailing `/`) |
| `comment` | string | no | Optional comment of at most 280 weighted characters (every URL counts as 23). Absent means a plain repost; present means a quote repost and must be non-blank text |

## Cost and dry run

Prices come from `packages/x/rates.json` (bundled rates read `2026-11-17`, currency `USD`):

| Action | Cost |
| --- | --- |
| Plain repost or text-only quote | `$0.015` |
| Quote carrying a URL | `$0.200` |
| Read-back (`verify`) | `$0.005` |
| Account read at send time (`whoami`) | `$0.010` |

A plain repost or text-only quote totals `$0.030 USD`; a quote carrying a URL totals `$0.215 USD`.

`facet run <piece> --dry-run` runs offline and needs no credentials:

- Resolves `target` and validates `comment`, warning if `comment` exceeds 280 weighted characters or contains a URL that raises the write price.
- Returns one preview entry with `text` set to `comment` (quote) or `Repost of <id>` (plain repost), `account = "@not-read"`, `media = []`, `warnings`, and `cost` (the write price).
- Lists warnings itemizing the write price, read-back price, account-read price, total, rate date (`2026-11-17`), and any missing secrets. For plain reposts, it also notes that if X returns no id, one lookup of up to 5 recent posts is used to find it.

## Run, verification, and preview

- **Run**: refuses a `comment` over 280 weighted characters before making any network call. Reads the authenticated account once (`whoami`) to get the user id and `@<username>`, then:
  - For a quote, calls `POST /2/tweets` with `text` and `quote_tweet_id`.
  - For a plain repost, calls `POST /2/users/{user_id}/retweets` with `tweet_id` and requires `data.retweeted` to be `true`. If the response carries no `id` or `rest_id`, it falls back to `GET /2/users/{user_id}/tweets?max_results=5&tweet.fields=referenced_tweets` and selects the newest own post referencing `{type: "retweeted", id: <target>}` with a non-empty string id (a repost older than the 5 most recent posts is not found).
  - Returns the receipt `post` object with `network = "x"`, `account = "@<username>"`, `state = "published"`, one entry `{"id": "<post_id>", "url": "https://x.com/i/status/<post_id>"}`, and `cost` equal to write + read-back + account read.
- **Verify**: requires the receipt's `posts` list to contain exactly one entry with a non-empty string `id`, reads it back via `GET /2/tweets` with `tweet.fields=text,attachments,referenced_tweets`, and checks that `referenced_tweets` points at `<target>` as `retweeted` (plain repost) or `quoted` (quote). For quotes, it also checks that the text matches `comment` (ignoring URL rewrites such as `t.co`). Returns `{"state": "published", "media": []}`.
- **Preview**: requires a receipt asset with exactly one `posts` entry carrying a non-empty string `url`, and writes `<receipt>.preview.json` (preview schema `1`, kind `"post"`) with `images: []` and one post entry carrying `text` (`comment` or `Repost of <id>`), `url`, and `media: []`.

## Bundled example

```sh
facet example x.repost --run
```

The example lives at `packages/x/examples/repost.toml` (a quote repost targeting a post URL) and can be dry-run without sending anything via `facet run repost.toml --dry-run`.
