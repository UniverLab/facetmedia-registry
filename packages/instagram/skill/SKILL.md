---
name: instagram
description: Publish an image, a reel or a carousel to the lab's Instagram professional account through the Instagram API with Instagram Login; also signs in, renews the token and runs the doctor.
---
# instagram

The `instagram` package publishes to an Instagram professional (business or
creator) account with the lab's own Meta app and keys. It is experimental. It
covers the sign-in: the access token, its renewal with `facet auth login instagram`,
and `facet doctor instagram`. It posts one image, one reel or a carousel:
`facet run instagram.post --dry-run` shows the post before the OK, and
`facet run instagram.post` publishes it after the OK. The receipt carries the
permalink, `processing` or `unknown`. `verify` reads the post back from Instagram
right after the send and answers its state and its media: one entry for an image
or a reel, one per child for a carousel. A post Instagram does not hold yet is
recorded as `processing`; `facet check` settles it once Instagram serves the media,
and fails it when it is still unsettled more than 24 hours after `sent_at`.

## When to use

- When the lab sets up or renews its Instagram access token.
- When `facet doctor instagram` reports a missing secret or an expiry under ten days.

Requirement: the account must be a professional account. Personal accounts
cannot publish through the API.

## Authentication

The agent never handles a secret: it never asks the user to paste one into
the conversation, and it never runs `facet secret set` or `facet auth login`
with a value on a command line. The user connects the account in their own
terminal, in this order.

1. The user creates a Meta app of type Business in the Meta App Dashboard (developers.facebook.com/apps), adds the Instagram product, and opens **Instagram** > **API setup with Instagram login** > **3. Set up Instagram business login** > **Business login settings**.
2. The user copies the **Instagram App ID** and the **Instagram App Secret** from that panel (not the Meta app's own ID and secret) and stores them with `facet secret set instagram client-id` and `facet secret set instagram client-secret`; each value is typed at a hidden prompt.
3. The user adds the OAuth redirect URI `http://127.0.0.1:8080/callback/` in the same panel, character for character; it is the default `redirect-uri` and needs nothing stored. If the panel refuses the http address, the user registers an https address they own instead, stores it with `facet secret set instagram redirect-uri`, and the sign-in later asks them to paste the address the browser ends on.
4. The user adds the lab's account to the app (**Instagram** > **API setup with Instagram login** > **Add account**, accepting the invitation from the account) with `instagram_business_basic` and `instagram_business_content_publish`; for an account the person owns, Standard Access is enough. The account must be professional, business or creator.
5. The user runs `facet auth login instagram`, approves in the browser, and the sign-in stores the long-lived `access-token` and its expiry `token-expires-at`. The same command renews the token before 60 days pass, needing neither `client-id` nor `client-secret`, and the user never types `token-expires-at` by hand. As an alternative, the user generates the token by hand under **Generate access tokens** and stores it with `facet secret set instagram access-token`.
6. The user creates a private Cloudflare R2 bucket and an API token limited to read, write and delete on that one bucket; the docs page has the steps.
7. The user stores the five storage values, each with its own command: `facet secret set instagram storage-endpoint`, `storage-bucket`, `storage-region` (`auto` for R2), `storage-access-key` and `storage-secret-key`.
8. The user runs `facet doctor instagram` and reads which secrets are set; `facet doctor instagram --full` also checks that the account is a business or creator account.

No secret value is printed, logged or recorded.

## Pieces

The media decides the shape of a post, and `instagram.post` takes only a
`caption` and a `media` array. Each media item has a `path`, resolved relative
to the piece, and an `alt` text for a single image. The examples in
`packages/instagram/examples/` show each one, and `facet registry validate` accepts them:

- `image.toml`: one image, an image post with `alt` text.
- `reel.toml`: one `.mp4` or `.mov` video, a reel.
- `carousel.toml`: two to twenty items, images or videos in any mix, a carousel.

## Judging the result

`facet doctor instagram` passes when the sign-in and storage secrets are stored
and the token lasts more than ten days. `facet doctor instagram --full` also
reads the account and passes only for a business or creator account.

## Pitfalls

- A refused renewal keeps the stored token; generate a fresh token in the App
  Dashboard and store it again.
- A personal account fails the full doctor; switch it to a professional account.
- A `processing` receipt is not a failure: run `facet check` once Instagram serves the post.
- An `unknown` receipt means the publish answer was lost: look at the account in the Instagram app before sending again.
