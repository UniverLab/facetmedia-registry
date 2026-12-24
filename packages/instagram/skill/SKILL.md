---
name: instagram
description: Publish to the lab's Instagram professional account through the Instagram API with Instagram Login; this release signs in, renews the token and runs the doctor.
---
# instagram

The `instagram` package will publish to an Instagram professional (business or
creator) account with the lab's own Meta app and keys. This release covers the
sign-in only: the access token, its renewal with `facet auth login instagram`,
and `facet doctor instagram`. Posting arrives in a later release.

## When to use

- When the lab sets up or renews its Instagram access token.
- When `facet doctor instagram` reports a missing secret or an expiry under ten days.

Requirement: the account must be a professional account. Personal accounts
cannot publish through the API.

## Pieces

`instagram.post` is declared but not yet available: every verb answers
`instagram posting is not available in this version`.

## Authentication

Store the two secrets:

- `access-token`: the long-lived Instagram User token generated in the Meta App
  Dashboard under Instagram > API setup with Instagram login > Generate access
  tokens. Store it with `facet secret set instagram access-token`.
- `token-expires-at`: produced by `facet auth login instagram`, which renews the
  access token in place. Never type it by hand.

No secret value is printed, logged or recorded.

## Judging the result

`facet doctor instagram` passes when both secrets are stored and the token lasts
more than ten days. `facet doctor instagram --full` also reads the account and
passes only for a business or creator account.

## Pitfalls

- A refused renewal keeps the stored token; generate a fresh token in the App
  Dashboard and store it again.
- A personal account fails the full doctor; switch it to a professional account.
