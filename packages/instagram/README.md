# instagram

Publishes an image, a reel or a carousel to the lab's Instagram professional account through the Instagram API with Instagram Login. It is experimental. Full user documentation is in `docs/instagram.md`.

## Requirements

- An Instagram professional account, business or creator.
- A Meta app of type Business with the Instagram product, API setup with Instagram login, the account added to the app, and the permissions `instagram_business_basic` and `instagram_business_content_publish`. For an account you own, Standard Access is enough.
- A private S3-compatible bucket for staging the media. Instagram only reads media from a URL.

## Setup

Generate the access token in the Meta App Dashboard under Instagram > API setup with Instagram login > Generate access tokens, then store it with `facet secret set instagram access-token`.

Renew the token before 60 days pass with `facet auth login instagram`, which stores its expiry as `token-expires-at`. `facet doctor instagram` warns 10 days before it expires.

Store the five `storage-*` secrets with `facet secret set instagram <name>`: `storage-endpoint`, `storage-bucket`, `storage-region`, `storage-access-key` and `storage-secret-key`. The docs page has the Cloudflare R2 walkthrough.

## Posting

`instagram.post` takes a `caption` and a `media` array; each item has a `path` and, for a single image, an `alt` text. One image is an image post, one video is a reel, and two to twenty items are a carousel.

`facet run instagram.post --dry-run` shows the post and sends nothing. `facet run instagram.post` shows the same preview, asks for the explicit OK, publishes, and reads the permalink back.
