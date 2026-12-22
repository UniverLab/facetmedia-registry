# linkedin

User-facing notes for the `linkedin` package (`0.2.0`), focusing on the `linkedin.reshare` capability alongside `linkedin.post`. Both capabilities run through the LinkedIn Posts API with the same OAuth sign-in and five stored secrets (`client-id`, `client-secret`, `access-token`, `refresh-token`, `org-id`), charge nothing (`cost` is null), and read the published post back. Credentials stay in the runner; the reshare module borrows runner helpers and never reads secrets directly.

## Reshare with optional commentary (`linkedin.reshare`)

`linkedin.reshare` (kind `post`, outward) reshares a single post from an organization account, either plainly or with commentary:

| Input | Type | Required | Notes |
| --- | --- | --- | --- |
| `author` | string | yes | Organization URN matching `^urn:li:organization:[0-9]+$` (for example `urn:li:organization:1234567`) |
| `target` | string | yes | Post URN (`urn:li:share:{id}` or `urn:li:ugcPost:{id}`, numeric id) or an `http(s)` URL on `linkedin.com` / `www.linkedin.com` with path `/feed/update/urn:li:{share\|ugcPost}:{id}` |
| `commentary` | string | no | Optional commentary of at most 3000 characters. Absent makes a plain reshare; when present it must be non-blank text |

`target` is trimmed of leading and trailing whitespace before matching. Feed URLs cannot carry a query string, fragment, percent-encoded path, or embedded whitespace, and other hosts, `/posts/` URLs, activity URNs, non-post URNs, and blank or non-string values are refused with `invalid_input` naming the accepted forms: `urn:li:share:{id}, urn:li:ugcPost:{id}, or linkedin.com/feed/update/urn:li:{share|ugcPost}:{id}`.

## Dry run

`facet run <piece> --dry-run` runs offline and needs no credentials:

- Validates `author`, `target`, and `commentary`, warning if `commentary` exceeds 3000 characters without refusing the dry run.
- Returns one preview entry with `text` set to `commentary` or `Reshare of <target>` (plain reshare), `account = "@not-read"`, `media = []`, `warnings`, and `cost` null.
- Lists group warnings naming the resolved target and author (`PUBLIC` on the organization's feed), that accepted posts are public at once (LinkedIn keeps no drafts), never to re-send a receipt, any missing secrets (`client-id`, `client-secret`, `access-token`, `refresh-token`, `org-id`), and that the dry run uses the documented text limit with no network call.

## Run, verification, and preview

- **Run**: validates inputs and refuses a `commentary` over 3000 characters before reading credentials or making any network call. Reads the organization's display name and a working token (refreshing once on expiry with store-back), then calls `POST /rest/posts` with `visibility: "PUBLIC"`, `distribution` (`feedDistribution: "MAIN_FEED"`, empty `targetEntities` and `thirdPartyDistributionChannels`), `lifecycleState: "PUBLISHED"`, `isReshareDisabledByAuthor: false`, `reshareContext: {"parent": "<target>"}`, and `commentary` when given (omitted for a plain reshare). Reads the Post ID from the `x-restli-id` response header and returns `tool` (`{"name": "LinkedIn", "version": "0.2.0"}`) and the receipt `post` object with `network = "linkedin"`, `account` (the organization display name), `state = "published"`, one entry `{"id": "<post_id>", "url": "https://www.linkedin.com/feed/update/<post_id>"}`, and `cost` null.
- **Verify**: requires the receipt's `posts` list to contain exactly one entry with a non-empty string `id`, re-validates `target` and `commentary` from the run inputs, reads the reshare back via `GET /rest/posts/{encoded_id}` (refreshing once on expiry), asserts `reshareContext.parent` equals the normalized `target`, and when `commentary` was given asserts the read-back `commentary` matches it. Returns `{"state": "published", "media": []}`.
- **Preview**: requires a receipt asset with exactly one `posts` entry carrying a non-empty string `url`, re-validates `target` and `commentary` from the run inputs, and writes `<receipt>.preview.json` (preview schema `1`, kind `"post"`) with `images: []`, a `summary` truncated to 160 characters, and one post entry carrying `text` (`commentary` or `Reshare of <target>`), `url`, and `media: []`.

## Bundled example

```sh
facet example linkedin.reshare --run
```

The example lives at `packages/linkedin/examples/reshare.toml` (a reshare with commentary targeting a share URN) and can be dry-run without sending anything via `facet run reshare.toml --dry-run`. Omit `commentary` for a plain reshare.
