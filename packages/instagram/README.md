# instagram

Publishes an image, a reel or a carousel to the lab's Instagram professional account through the Instagram API with Instagram Login. It is experimental. Full user documentation is in `docs/instagram.md`.

## Requirements

- An Instagram professional account, business or creator.
- A Meta app of type Business with the Instagram product, API setup with Instagram login, the account added to the app, and the permissions `instagram_business_basic` and `instagram_business_content_publish`. For an account you own, Standard Access is enough.
- A private S3-compatible bucket for staging the media. Instagram only reads media from a URL.

## Setup

Create a Meta app of type Business, add the Instagram product, and open Instagram > API setup with Instagram login > 3. Set up Instagram business login > Business login settings. Copy the Instagram App ID and the Instagram App Secret (not the Meta app's own ID and secret) and store them with `facet secret set instagram client-id` and `facet secret set instagram client-secret`.

Add the OAuth redirect URI `http://127.0.0.1:8080/callback/` in the same Business login settings panel, character for character; it is the default `redirect-uri`. If the panel refuses the http address, register an https address you own instead, store it with `facet secret set instagram redirect-uri`, and the sign-in asks you to paste the address the browser ends on.

Add the lab's professional account to the app (Instagram > API setup with Instagram login > Add account, accepting the invitation from the account) with the permissions `instagram_business_basic` and `instagram_business_content_publish`, then run `facet auth login instagram`. It opens the browser, you approve, and it stores the long-lived `access-token` and its expiry `token-expires-at`.

Renew the token before 60 days pass with the same `facet auth login instagram`, which needs neither `client-id` nor `client-secret`. `facet doctor instagram` warns 10 days before it expires. As an alternative, generate the token by hand under Generate access tokens and store it with `facet secret set instagram access-token`.

Store the five `storage-*` secrets with `facet secret set instagram <name>`: `storage-endpoint`, `storage-bucket`, `storage-region`, `storage-access-key` and `storage-secret-key`. The docs page has the Cloudflare R2 walkthrough.

## Posting

`instagram.post` takes a `caption` and a `media` array; each item has a `path` and, for a single image, an `alt` text. One image is an image post, one video is a reel, and two to twenty items are a carousel.

`facet run instagram.post --dry-run` shows the post and sends nothing. `facet run instagram.post` shows the same preview, asks for the explicit OK, publishes, and reads the permalink back.
