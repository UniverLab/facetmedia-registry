---
name: instagram
description: Publish one image to the lab's Instagram professional account through the Instagram API with Instagram Login; also signs in, renews the token and runs the doctor.
---
# instagram

The `instagram` package publishes to an Instagram professional (business or
creator) account with the lab's own Meta app and keys. It publishes one image and
covers the sign-in: the access token, its renewal with `facet auth login instagram`,
and `facet doctor instagram`. It also posts one image: `facet run instagram.post --dry-run`
shows the post before the OK, and `facet run instagram.post` publishes it. Reels and carousels
follow in a later release.

## When to use

- When the lab sets up or renews its Instagram access token.
- When `facet doctor instagram` reports a missing secret or an expiry under ten days.

Requirement: the account must be a professional account. Personal accounts
cannot publish through the API.

## Pieces

`instagram.post` publishes one image with its caption and alt text. `dry-run`
validates them and sends nothing; `run` publishes after the explicit OK and writes
the receipt with the permalink, `processing` or `unknown`. `verify` reads the post
back from Instagram right after the send and answers its state and its media: one
entry for an image or a reel, one per child for a carousel. A post Instagram does not
hold yet is recorded as `processing`; `facet check` settles it once Instagram serves
the media, and fails it when it is still unsettled more than 24 hours after `sent_at`.
`preview` is not available in this version.

## Authentication

Store the sign-in secrets:

- `access-token`: the long-lived Instagram User token generated in the Meta App
  Dashboard under Instagram > API setup with Instagram login > Generate access
  tokens. Store it with `facet secret set instagram access-token`.
- `token-expires-at`: produced by `facet auth login instagram`, which renews the
  access token in place. Never type it by hand.

A real post also needs the private bucket that stages the JPEG for Meta:

- `storage-endpoint`, `storage-bucket`, `storage-region`,
  `storage-access-key`, `storage-secret-key`: store each with
  `facet secret set instagram <name>`.

No secret value is printed, logged or recorded.

## Judging the result

`facet doctor instagram` passes when the sign-in and storage secrets are stored
and the token lasts more than ten days. `facet doctor instagram --full` also
reads the account and passes only for a business or creator account.

## Pitfalls

- A refused renewal keeps the stored token; generate a fresh token in the App
  Dashboard and store it again.
- A personal account fails the full doctor; switch it to a professional account.
