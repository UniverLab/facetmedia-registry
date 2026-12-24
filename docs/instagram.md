# instagram

The `instagram` package publishes an image, a reel or a carousel to an Instagram professional account through the Instagram API with Instagram Login. It also covers the sign-in and the checks.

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

## Posting an image, a reel or a carousel

`instagram.post` takes a `caption` (at most 2200 characters and 30 hashtags) and a `media` array of one to twenty items, each a `path` resolved from the piece. The media decides the shape, with no other input:

- One image is a single image post. It needs `alt` text of at most 1000 characters.
- One `.mp4` or `.mov` video is a reel. Its `alt` is not sent.
- Two to twenty items, images or videos in any mix, are a carousel, published in the order given. The same file may appear more than once; each copy is staged on its own. Instagram crops all images in a carousel to the aspect ratio of the first one; facet never crops.

Images may be PNG, WebP, JPEG or BMP. Anything else is refused before any upload.

`facet run <piece> --dry-run` validates the caption and the media, converts each image to the JPEG Instagram will take, then shows the post without sending anything or calling Instagram; its warnings name the shape and, for a carousel, the number of objects that will be staged. A real `facet run <piece>` asks for the OK first, reads the account and its publishing quota, stages each file in the private bucket, waits for Meta to finish every container (a carousel's children first, in order, then the carousel itself), deletes the staged objects, publishes and reads the permalink back. A reel or a child that is not finished after five minutes, or that reports an error, ends the run with nothing published; the run can be repeated. A carousel counts as one publication against the quota. The account must be a business or creator account with quota left; the receipt is `published` with the permalink, `processing` when the permalink is not readable yet, or `unknown` when Instagram's answer to the publish was lost — check the account in the Instagram app before sending again. `facet check` reads back the post's state and media count; the caption is compared when the post is sent. A `processing` receipt is settled by `facet check` once Instagram serves the post; a post still unsettled more than 24 hours after it was sent fails the check with exit 3 and its receipt becomes `unknown`.

## Signing in and renewing

`facet auth login instagram` renews the stored access token in place and stores its new expiry. Run it before the token expires; `facet doctor instagram` warns when less than ten days remain. If Meta refuses the renewal, the stored token stays as it was and the error asks for a fresh token generated in the App Dashboard.

## Checking setup with `doctor`

```sh
facet doctor instagram
facet doctor instagram --full
```

- The quick depth checks that `access-token`, `token-expires-at` and the five `storage-*` secrets are stored, and that the token lasts more than ten days. A missing storage secret fails with the `facet secret set instagram <name>` command that stores it.
- The full depth also reads the account and passes only for a business or creator account.
