# instagram

The `instagram` package publishes one image to an Instagram professional account through the Instagram API with Instagram Login. It also covers the sign-in and the checks. Reels and carousels follow in a later release.

## Requirements

- An Instagram professional account (business or creator). Personal accounts cannot publish through the API.
- A Meta app the lab owns, with Instagram API setup with Instagram login enabled.

## Secrets

| Secret | How it is stored |
| --- | --- |
| `access-token` | The long-lived token generated in the Meta App Dashboard under Instagram > API setup with Instagram login > Generate access tokens, stored with `facet secret set instagram access-token` |
| `token-expires-at` | The expiry (UTC) that `facet auth login instagram` stores when it renews the token |
| `storage-endpoint` | The S3-compatible API address of the private staging bucket, `https://` only (Cloudflare R2 is the example), stored with `facet secret set instagram storage-endpoint` |
| `storage-bucket` | The name of that private bucket, stored with `facet secret set instagram storage-bucket` |
| `storage-region` | The bucket's signing region (`auto` for Cloudflare R2), stored with `facet secret set instagram storage-region` |
| `storage-access-key` | The access key ID of an API token with read, write and delete on that one bucket only, stored with `facet secret set instagram storage-access-key` |
| `storage-secret-key` | The secret key paired with it, stored with `facet secret set instagram storage-secret-key` |

No secret value is printed, logged or recorded.

## Posting one image

`instagram.post` takes a `caption` (at most 2200 characters and 30 hashtags) and one `media` item: a `path` resolved from the piece and `alt` text of at most 1000 characters, required for the only image. This version posts exactly one image; reels and carousels are refused until a later release.

`facet run <piece> --dry-run` validates the caption and converts the image to the JPEG Instagram will take, then shows the post without sending anything or calling Instagram. A real `facet run <piece>` asks for the OK first, reads the account and its publishing quota, stages the JPEG in the private bucket, waits for Meta to finish the container, deletes the staged object, publishes and reads the permalink back. The account must be a business or creator account with quota left; the receipt is `published` with the permalink, `processing` when the permalink is not readable yet, or `unknown` when Instagram's answer to the publish was lost — check the account in the Instagram app before sending again.

## Signing in and renewing

`facet auth login instagram` renews the stored access token in place and stores its new expiry. Run it before the token expires; `facet doctor instagram` warns when less than ten days remain. If Meta refuses the renewal, the stored token stays as it was and the error asks for a fresh token generated in the App Dashboard.

## Checking setup with `doctor`

```sh
facet doctor instagram
facet doctor instagram --full
```

- The quick depth checks that `access-token`, `token-expires-at` and the five `storage-*` secrets are stored, and that the token lasts more than ten days. A missing storage secret fails with the `facet secret set instagram <name>` command that stores it.
- The full depth also reads the account and passes only for a business or creator account.
