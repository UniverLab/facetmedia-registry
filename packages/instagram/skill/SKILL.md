---
name: instagram
description: Publish an image, a reel or a carousel to the lab's Instagram professional account through the Instagram API with Unified Login; also signs in, validates the token and runs the doctor.
---
# instagram

The `instagram` package publishes to an Instagram professional (business or
creator) account with the lab's own Meta app and keys. It is experimental. It
covers the sign-in: the access token, its validation with `facet auth login instagram`,
and `facet doctor instagram`. It posts one image, one reel, one story or a carousel:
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

1. The user creates a Meta app of type Business in the Meta App Dashboard (developers.facebook.com/apps), adds the Instagram product, and opens its **Use cases** (Casos de uso), then **Instagram** > **API setup with Unified login** (Configuración de la API con inicio de sesión unificado).
2. The user opens **Create new configuration** (Crear una configuración nueva), copies the **configuration ID** (a plain identifier, not a secret) and stores it with `facet secret set instagram config-id`.
3. The user copies the **Meta App ID** and the **Meta App Secret** from **Settings** > **Basic** (the app's own ID and secret) and stores them with `facet secret set instagram client-id` and `facet secret set instagram client-secret`; each value is typed at a hidden prompt.
4. The user registers an `https` address they own as the OAuth redirect URI in the same **API setup with Unified login** panel, character for character; there is no default. They store it with `facet secret set instagram redirect-uri`, and the sign-in later asks them to paste the address the browser ends on. The page behind the address does not need to exist, but it must not redirect, because a redirect loses the code.
5. The user adds the lab's account to the app (**Instagram** > **API setup with Unified login** > **Add account**, accepting the invitation from the account) **with the Instagram Tester (Evaluador de Instagram) role, not the pre-selected Developer (Desarrollador) role**, which fails with "does not resolve to a valid user ID". The account must be professional, business or creator, with `instagram_basic` and `instagram_content_publish`; for an account the person owns, Standard Access is enough.
6. The user runs `facet auth login instagram`, pastes the panel login URL once (the sign-in takes `client-id`, `config-id` and `redirect-uri` from it), approves in the browser, pastes the address the browser ends on, and, when several accounts share the login, types the `username` to connect. The sign-in stores the `access-token`, the `signin-method` (`unified`) and, when Meta reports an expiry, its `token-expires-at`; a token with no expiry does not expire. The same command on a stored token validates it instead of renewing it, because a Unified Login token has no refresh. As an alternative, the user generates the token by hand under **Generate access tokens** (Generar tokens de acceso) and stores it with `facet secret set instagram access-token`.
7. For images, reel covers and old-method accounts, the user creates a private Cloudflare R2 bucket (or an AWS S3 bucket, or any S3-compatible storage) and an API token limited to read, write and delete on that one bucket; the docs page has the steps. A video-only piece with no cover on a Unified Login account needs no bucket: the video is uploaded from disk.
8. When a bucket is needed, the user stores the five storage values, each with its own command: `facet secret set instagram storage-endpoint`, `storage-bucket`, `storage-region` (`auto` for R2), `storage-access-key` and `storage-secret-key`.
9. The user runs `facet doctor instagram` and reads which secrets are set; `facet doctor instagram --full` also checks the assigned Instagram accounts.

No secret value is printed, logged or recorded.

## Pieces

The media decides the shape of a post, and `instagram.post` takes a
`caption`, a `media` array, an optional `story` flag and an optional reel
cover (`cover` or `cover-at`). Each media item has a `path`, resolved relative
to the piece, and an `alt` text for a single image. The examples in
`packages/instagram/examples/` show each one, and `facet registry validate` accepts them:

- `image.toml`: one image, an image post with `alt` text.
- `reel.toml`: one `.mp4` or `.mov` video, a reel.
- `carousel.toml`: two to twenty items, images or videos in any mix, a carousel.
- A story is one video with `story = true`; it needs a Unified Login account and takes no caption.

A reel takes one optional cover: `cover` is a PNG, JPEG or WebP image resolved
relative to the piece, staged in the bucket and sent as `cover_url`, and
`cover-at` is an instant of the video in seconds, sent as `thumb_offset` in
whole milliseconds with no bucket. Give one or the other, never both; a cover
on anything but a reel is refused. Meta crops a cover image that is not 9:16
to its middle 9:16.

## Reading metrics

`instagram.metrics` reads a published post's insights and writes `<name>.json`; it sends nothing. Give `post` as the receipt file or the media id and `name` as the output base name. It needs a Unified Login connection with `instagram_manage_insights`: a refused permission names that permission, and the fix is to add it to the configuration and sign in again with `facet auth login instagram`. An old-method token is refused. A carousel or an item with no insights is refused before any insights call. Tell the person the data can be up to 48 hours late, and that story data lasts 24 hours.

## Judging the result

`facet doctor instagram` passes when the sign-in and storage secrets are stored (on a Unified Login account the storage secrets pass as optional, since a video-only piece with no cover needs none):
an expiry under ten days fails, and a token with no expiry passes as "the token
does not expire". `facet doctor instagram --full` also reads the assigned accounts
and passes when at least one is assigned.

## Pitfalls

- A refused validation keeps the stored token; remove it with `facet secret rm
  instagram access-token` and run `facet auth login instagram` again, or generate
  a fresh token in the App Dashboard and store it again.
- An account with no assigned Instagram login fails the full doctor; add it with
  the Instagram Tester role, not Developer.
- A personal account fails publishing; switch it to a professional account.
- A `processing` receipt is not a failure: run `facet check` once Instagram serves the post.
- An `unknown` receipt means the publish answer was lost: look at the account in the Instagram app before sending again.
