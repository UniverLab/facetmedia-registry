# instagram

Publishes an image, a reel, a story or a carousel to the lab's Instagram professional account through the Instagram API with Unified Login. It is experimental. Full user documentation is in `docs/instagram.md`.

## Requirements

- An Instagram professional account, business or creator.
- A Meta app of type Business with the Instagram product, API setup with Unified login (Configuración de la API con inicio de sesión unificado), the account added to the app, and the permissions `instagram_basic` and `instagram_content_publish` (add `instagram_manage_insights` to read metrics). For an account you own, Standard Access is enough.
- A private S3-compatible bucket for staging images, covers and old-method media, which Instagram reads from a URL. A video on a Unified Login account is uploaded from disk and needs no bucket unless the reel names a `cover` image.

## Setup

Create a Meta app of type Business, add the Instagram product, and open its Use cases (Casos de uso). Then open Instagram > API setup with Unified login and its Create new configuration (Crear una configuración nueva): copy the `config-id` (a plain identifier, not a secret) and store it with `facet secret set instagram config-id`.

In the App Dashboard open Settings > Basic and copy the Meta App ID and the Meta App Secret (the app's own ID and secret); store them with `facet secret set instagram client-id` and `facet secret set instagram client-secret`.

Register an `https` address you own as the OAuth redirect URI in the same API setup with Unified login panel, character for character; there is no default `redirect-uri`. Store it with `facet secret set instagram redirect-uri`, and the sign-in later asks you to paste the address the browser ends on. The page behind the address does not need to exist, but the browser must not redirect away from it, because a redirect loses the code.

Add the lab's professional account to the app (Instagram > API setup with Unified login > Add account, accepting the invitation from the account) with the Instagram Tester (Evaluador de Instagram) role, not the pre-selected Developer (Desarrollador) role, which fails with "does not resolve to a valid user ID". The account needs the permissions `instagram_basic` and `instagram_content_publish`; then run `facet auth login instagram`. It shows the panel login URL for you to paste once (it takes `client-id`, `config-id` and `redirect-uri` from it), opens the browser, you approve, and it stores the `access-token`, the `signin-method` (`unified`) and, when Meta reports an expiry, its `token-expires-at`. A token with no expiry does not expire.

A stored unified token has no refresh: the same `facet auth login instagram` validates it instead. `facet doctor instagram` warns 10 days before an expiry, and says so when the token does not expire. As an alternative, generate the token by hand under Generate access tokens (Generar tokens de acceso) and store it with `facet secret set instagram access-token`.

Store the five `storage-*` secrets with `facet secret set instagram <name>`: `storage-endpoint`, `storage-bucket`, `storage-region`, `storage-access-key` and `storage-secret-key`. Only images, covers and old-method accounts need them; a video-only piece with no cover on a Unified Login account needs none. For Cloudflare R2, `storage-endpoint` is `https://<account-id>.r2.cloudflarestorage.com` and `storage-region` is `auto`. For AWS S3, `storage-endpoint` is `https://s3.<region>.amazonaws.com`, `storage-region` is the bucket's own region (for example `eu-west-1`), and the access key and secret key are those of an IAM user limited to that one bucket; the other three values are the same. Any S3-compatible storage works. The docs page has the walkthrough.

## Metrics

`instagram.metrics` reads a published post's insights (views, reach, saves, shares, interactions, comments, likes and a reel's watch time) into `<name>.json`. It needs a Unified Login connection and the permission `instagram_manage_insights`; the owner's own account needs no App Review. A metric Meta leaves out is `null`.

## Posting

`instagram.post` takes a `caption`, a `media` array, an optional `story` flag and an optional reel cover (`cover` or `cover-at`); each item has a `path` and, for a single image, an `alt` text. One image is an image post, one video is a reel, two to twenty items are a carousel, and `story` set to `true` on one video is a story (Unified Login only). A reel cover is a PNG, JPEG or WebP image (`cover`, staged in the bucket and sent as `cover_url`) or an instant of the video in seconds (`cover-at`, sent as `thumb_offset` with no bucket); a cover on anything but a reel is refused, and Meta crops a cover image that is not 9:16 to its middle 9:16.

`facet run instagram.post --dry-run` shows the post and sends nothing. `facet run instagram.post` shows the same preview, asks for the explicit OK, publishes, and reads the permalink back.
