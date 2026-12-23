# tiktok

Sends one video or a photo set to the lab's TikTok account inbox as a
draft through the Content Posting API, then reads its publish status
back. Videos upload from a local file in chunks; photos are only taken
from URLs on a domain the TikTok app has verified. Drafts wait in the
app's inbox for the user to finish them with one tap — the package sends
videos and photo sets to the account's inbox as drafts, never posts
directly and never publishes in public; the person finishes and
publishes the draft inside TikTok. TikTok's Content Sharing Guidelines
(https://developers.tiktok.com/doc/content-sharing-guidelines, last
updated November 30, 2026) state that content posted by an unaudited
client — one that has not passed the Direct Post audit — is restricted
to private viewing, `SELF_ONLY`; that an unaudited client can allow up
to 5 users to post in a 24 hour window; and that every account using the
client must be private at the time of posting. To make a post public,
the account owner first switches the account to public and then sets the
post to "Everyone" in TikTok. The whole package is stdlib — a thin
vendored client, no SDK — so it runs anywhere the facet lock runs.

## Capability and pieces

`tiktok.post` — post kind, outward:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `caption` | string | yes | — | The caption the user should paste in the TikTok app; for a video draft it does not travel, and for a photo draft it is the description when none is given |
| `video` | path | no | — | One local video file (MP4, WebM, MOV, at most 4 GiB), refused together with photos |
| `photos` | array | no | — | The photo set, each entry a `url` on a verified domain over https, refused together with a video |
| `title` | string | no | — | A photo draft's title, sent with the upload at most 90 UTF-16 units; ignored for a video |
| `description` | string | no | caption | A photo draft's description, sent with the upload at most 4000 UTF-16 units; ignored for a video |

Exactly one of `video` and `photos` must be set. The receipt's post
carries state `draft`, one `{id, url, text}` entry with TikTok's `publish_id`,
the account's profile URL and the caption to paste — a draft has no URL of
its own until the user posts it — and `warnings` naming what the draft
carries and what the person still sets in the app. A draft may stay `processing` for a few minutes while
TikTok handles the upload: the run waits up to three minutes for
`SEND_TO_USER_INBOX`, and if it is still `processing`, `facet check`
confirms it later.

The bundled `examples/inbox.toml` is the same shape with its clip beside
it; dry-run it with `facet run inbox.toml --dry-run`.
