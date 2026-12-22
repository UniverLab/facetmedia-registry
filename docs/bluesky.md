# bluesky

User-facing notes for the `bluesky` package (`0.2.0`), focusing on the `bluesky.repost` capability alongside `bluesky.post`. Both capabilities run through the AT Protocol with the same two stored secrets (`handle`, `app-password`), charge nothing (`cost` is null), and read the published post back.

## Repost and quote (`bluesky.repost`)

`bluesky.repost` (kind `post`, outward) reposts a single post plainly or as a quote carrying a comment:

| Input | Type | Required | Notes |
| --- | --- | --- | --- |
| `target` | string | yes | Post AT-URI (`at://did/app.bsky.feed.post/rkey`) or a `bsky.app/profile/<handle\|did>/post/<rkey>` URL |
| `comment` | string | no | Optional comment of at most 300 graphemes. Absent means a plain repost; present means a quote post and must be non-blank text |

## Dry run

`facet run <piece> --dry-run` runs offline and needs no credentials:

- Resolves `target` and validates `comment`, warning if `comment` exceeds 300 graphemes.
- Returns one preview entry with `text` set to `comment` (quote) or `Repost of <target>` (plain repost), `account = "(not set)"`, `media = []`, `warnings`, and `cost` null.
- Lists group warnings naming any missing secrets (`handle`, `app-password`); the dry run makes no network call.

## Run, verification, and preview

- **Run**: refuses a `comment` over 300 graphemes before making any network call. Signs in once, resolves the target to its strongRef (`uri`, `cid`) — mapping a handle to its DID and reading the target record for its CID — then:
  - For a plain repost, writes an `app.bsky.feed.repost` record carrying `subject` (`uri`, `cid`).
  - For a quote, writes an `app.bsky.feed.post` record carrying `text`, link/mention/hashtag facets, and an `app.bsky.embed.record` embed wrapping the target `subject`.
  - Returns the receipt `post` object with `network = "bluesky"`, `account` (the handle), `state = "published"`, one entry `{"id": "<repost_uri>", "url": "<bsky.app_url>"}`, and `cost` null.
- **Verify**: requires the receipt's `posts` list to contain exactly one entry with a non-empty string `id`, re-reads the target and comment from the run inputs, reads the repost back, and checks it points at the target: `subject.uri` for a plain repost, `embed.record.uri` plus matching `text` for a quote. Returns `{"state": "published", "media": []}`.
- **Preview**: requires a receipt asset with exactly one `posts` entry carrying a non-empty string `url`, and writes `<receipt>.preview.json` (preview schema `1`, kind `"post"`) with `images: []` and one post entry carrying `text` (`comment` or `Repost of <target>`), `url`, and `media: []`.

## Bundled example

```sh
facet example bluesky.repost --run
```

The example lives at `packages/bluesky/examples/repost.toml` (a quote repost targeting a post URL) and can be dry-run without sending anything via `facet run repost.toml --dry-run`. Omit `comment` for a plain repost.
