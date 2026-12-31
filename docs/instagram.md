# instagram

The `instagram` package publishes an image, a reel, a story or a carousel to an Instagram professional account through the Instagram API with Unified Login, and reads a published post's metrics. It is experimental: the commands and the receipt may change before a stable release.

Before a post goes out, facet shows it and asks for an explicit OK. After the send, facet reads the post back through its permalink.

## Requirements

- An Instagram professional account, business or creator. Personal accounts cannot publish through the API.
- A Meta app of type **Business**, with the **Instagram** product added. In its **API setup with Unified login** (Configuración de la API con inicio de sesión unificado) section, the account must be added to the app.
- The permissions `instagram_basic` and `instagram_content_publish` on the app; add `instagram_manage_insights` too to read a post's metrics.
- For an account you own, Standard Access is enough. App Review is not needed.
- A private S3-compatible bucket for staging images, covers and old-method media (see [Storage](#storage)). A video-only piece with no cover on a Unified Login account needs none.

## Sign-in

New apps cannot use "Instagram API with Instagram login": that setup is not available in the newest apps. Every new integration connects with Unified Login (Facebook Login for Business with an Instagram configuration). Accounts connected with the old method keep working untouched: their stored `access-token` keeps renewing through the old host with its refresh, and they never need to sign in again.

The first sign-in connects the account with your own Meta app, using Unified Login. In your own terminal, in this order:

1. Create a Meta app of type **Business** in the Meta App Dashboard (developers.facebook.com/apps), add the **Instagram** product, and open its **Use cases** (Casos de uso). Then open **Instagram** > **API setup with Unified login** (Configuración de la API con inicio de sesión unificado).
2. Under **API setup with Unified login**, open **Create new configuration** (Crear una configuración nueva) and copy the `config-id`. It is a plain identifier, not a secret. Store it with:

   ```sh
   facet secret set instagram config-id
   ```

3. In the App Dashboard open **Settings** > **Basic** and copy the **Meta App ID** and the **Meta App Secret**. They are the app's own ID and secret. Store them; facet reads each value from a hidden prompt, so it never appears on the command line:

   ```sh
   facet secret set instagram client-id
   facet secret set instagram client-secret
   ```

4. In the same **API setup with Unified login** panel, add the OAuth redirect URI: an `https` address you own, character for character. There is no default: the sign-in refuses anything that is not `https`. Store it with:

   ```sh
   facet secret set instagram redirect-uri
   ```

   The page behind the address does not need to exist, but the browser must not redirect away from it, because a redirect loses the code: the address bar is what is copied.

5. Add the lab's Instagram account to the app (**Instagram** > **API setup with Unified login** > **Add account**) and accept the invitation from the Instagram account **with the Instagram Tester (Evaluador de Instagram) role, not the pre-selected Developer (Desarrollador) role**, which fails with "does not resolve to a valid user ID". The account must be professional, business or creator, with the permissions `instagram_basic` and `instagram_content_publish` (add `instagram_manage_insights` to read metrics). For an account you own, Standard Access is enough and App Review is not needed.
6. Run the sign-in:

   ```sh
   facet auth login instagram
   ```

   It shows the panel login URL: paste the whole URL once and the sign-in takes `client-id`, `config-id` and `redirect-uri` from it (a `state` the URL carries is ignored and replaced by facet's own), or press Enter and type the three values separately. It then shows the browser address, which carries the Meta App ID (`client-id`), the configuration ID (`config-id`), the redirect URI (`redirect-uri`), `response_type=code`, `override_default_response_type=true`, `display=popup`, `prompt=login` and a state facet verifies. You approve, and paste the full address the browser ends on. When several Instagram accounts share the login, you type the `username` to connect; the first one is never picked silently. The sign-in stores the `access-token`, the `signin-method` (`unified`) and, when Meta reports an expiry, its `token-expires-at`. When Meta reports none, the token does not expire and nothing is stored for it.

A system-user token has no refresh: `facet auth login instagram` on a stored token validates it by reading the assigned accounts instead of renewing it.

As an alternative, generate the token by hand under **Instagram** > **API setup with Unified login** > **Generate access tokens** (Generar tokens de acceso) and store it with `facet secret set instagram access-token`. The next `facet auth login instagram` validates it by reading the assigned accounts and stores the `signin-method` beside it.

## Storage

Instagram does not accept uploaded files for images, and an account connected with the old method has its video read from a URL as well. For those, the media must sit in a bucket that Instagram can reach for a short time. Any S3-compatible storage works. The example below uses Cloudflare R2.

A video on an account connected with Unified Login needs no bucket: facet uploads a reel, a story or a carousel's video straight from disk. So a person who publishes only video with no cover needs none of the `storage-*` secrets; they are required for images, covers and for accounts connected with the old method.

1. Create a **private** bucket. Do not enable public access, and do not add any public rule.
2. Create an API token limited to read, write and delete on that one bucket. In R2 this is **Manage API tokens**, with the permission set to **Object Read & Write** scoped to the bucket. Copy the access key ID and the secret access key; the secret is shown once.
3. Store the five values in your own terminal:

   | Command | Where the value comes from |
   | --- | --- |
   | `facet secret set instagram storage-endpoint` | The bucket's S3 API address, `https://<account-id>.r2.cloudflarestorage.com`, shown in the R2 bucket settings. `https://` only. |
   | `facet secret set instagram storage-bucket` | The name of the bucket you created. |
   | `facet secret set instagram storage-region` | Enter `auto`. R2 uses this region for its S3 API. |
   | `facet secret set instagram storage-access-key` | The access key ID of the API token from step 2. |
   | `facet secret set instagram storage-secret-key` | The secret access key of the same token. |

The bucket stays private. For each object, facet hands Instagram a signed address that works for one hour. Objects live under the `facet/` prefix, and facet deletes each one as soon as Instagram has fetched it.

As a safety net, add a bucket lifecycle rule that expires objects under the `facet/` prefix after 1 day. Then an object that facet could not delete is removed anyway.

**AWS S3** works the same way with the same five secrets. Set `storage-endpoint` to `https://s3.<region>.amazonaws.com`, `storage-region` to the bucket's own region (for example `eu-west-1`), and use the access key and secret key of an IAM user that can read, write and delete on that one bucket. Any other S3-compatible storage works the same way: its HTTPS API address, its region, and a key pair limited to the one bucket.

If facet cannot delete a staged object, the run's receipt carries a warning that names the object, such as `could not delete facet/<name>: the object remains in the bucket`. The object is still in your bucket and you can delete it by hand, or let the 1-day rule remove it. Its address stops working after the hour, and the post does not depend on it.

## Posting an image, a reel, a story or a carousel

`instagram.post` takes a `caption`, a `media` array, an optional `story` flag and an optional reel cover (`cover` or `cover-at`). The media decides the shape:

| Shape | Media | Notes |
| --- | --- | --- |
| Image post | One image | Needs `alt` text, at most 1000 characters. |
| Reel | One `.mp4` or `.mov` video | The `alt` is not sent. |
| Carousel | Two to twenty items, images or videos in any mix | Published in the order given. The same file may appear more than once. |
| Story | One `.mp4` or `.mov` video, with `story = true` | Needs an account connected with Unified Login. The `caption` is not sent: Instagram shows a story without one. |

The `caption` is at most 2200 characters and at most 30 hashtags. Each `path` in `media` is resolved relative to the piece.

### Cover rules

- A reel takes one optional cover: `cover` is the path of a PNG, JPEG or WebP image, resolved relative to the piece, and `cover-at` is an instant of the video in seconds, zero or more. Give one or the other, never both; a cover on anything but a reel is refused before anything is sent.
- `cover-at` needs no bucket and no storage secret: the reel container is created with `thumb_offset` set to the instant in whole milliseconds. `cover` is converted to JPEG on your machine, staged in the bucket under the same rules and deleted at the end, and the container is created with `cover_url` set to its address; the storage secrets are required in this case.
- Meta crops a cover image that is not 9:16 to its middle 9:16. A missing or unreadable image, a negative instant or a value that is not a number is refused with the input's name.

### Image rules

- facet converts each image to JPEG on your machine, in a temporary folder. PNG, WebP, JPEG and BMP are accepted; anything else is refused before any upload.
- facet never crops. An image whose aspect ratio is outside 4:5 to 1.91:1 is refused, and so is a file over 8 MB.
- In a carousel, Instagram itself crops every image to the aspect ratio of the first one. facet warns about this in the preview.

### Video rules

- A video must be MP4 or MOV, at most 300 MB.
- On an account connected with Unified Login, a reel, a story or a carousel's video is uploaded from disk. An interrupted upload resumes from the byte Instagram confirmed, up to three times, and the progress is printed to the terminal.
- Instagram checks the codec, the duration and the frame rate. If one does not fit, Instagram's own message is shown in the run's output.

### Preview and OK

```sh
facet run instagram.post --dry-run
```

`--dry-run` validates the `caption` and the `media`, converts the images, and shows the post. It sends nothing and uploads nothing, and it does not call Instagram. Its warnings name the shape, which cover will be used (the image file, the instant in milliseconds, or Instagram's own choice) and, for an image that is not 9:16, Meta's middle 9:16 crop, the number of objects that will be staged, and, for a carousel, the cropping Instagram applies. An image or video whose record marks it as generated by a model also gets a warning that the post will be marked as AI-generated.

```sh
facet run instagram.post
```

A real run shows the same preview and asks for your explicit OK. After the OK, facet:

1. reads the account and its publishing limit from Instagram,
2. stages each image (and each old-method video) in the private bucket and uploads each Unified Login video from disk,
3. waits until Meta has processed every container (a carousel's items first, in order, then the carousel itself),
4. deletes the staged objects,
5. publishes, and reads the post back through its permalink.

A carousel counts as one publication against the publishing limit. If the limit is used up, the run stops before anything is uploaded.

A container that Meta reports as failed, or that is still not finished after five minutes, ends the run with nothing published. You can run it again.

An image or video whose record marks it as generated by a model is published with Instagram's AI label. The preview says so before the OK.

### Receipt and read-back

The receipt states what happened:

- `published`: the post is live, and the receipt carries its permalink.
- `processing`: Instagram does not serve the post yet, so its permalink cannot be read. Run `facet check` later; it settles the post once Instagram serves it. A post still unsettled more than 24 hours after it was sent fails the check with exit code 3.
- `unknown`: Instagram's answer to the publish was lost. Look at the account in the Instagram app before you send again. facet does not repeat the publish by itself.

`facet check` reads back the post's state and its media count. The read-back right after the send also compares the caption with yours; a different caption fails the run's verification with exit code 3.

## Reading a post's metrics

`instagram.metrics` reads how a published post did. It is read-only (it sends nothing to Instagram) and writes `<name>.json` in the output directory.

Its inputs are `post` (the post's receipt file, resolved relative to the piece, or its numeric Instagram media id) and `name` (the output base name: lowercase letters, digits and dashes). It first reads the media's type, product type and permalink, then calls `GET /{media-id}/insights` on the same API host as publishing with the metric list for that product type:

| `product_type` | Metrics requested |
| --- | --- |
| `reel` | `views`, `reach`, `saved`, `shares`, `total_interactions`, `comments`, `likes`, `ig_reels_avg_watch_time` |
| `feed` | `views`, `reach`, `saved`, `shares`, `total_interactions`, `comments`, `likes` |
| `story` | `views`, `reach`, `shares` |

The written `<name>.json` contains `media_id`, `permalink`, `product_type`, `read_at_utc` (UTC ISO-8601 timestamp), `metrics` (one `{"name", "value"}` entry per requested metric; any metric Meta leaves empty or does not support is `null`, never `0`), and `notes`: that insights can be up to 48 hours late, and that story insights last 24 hours. `facet check` confirms that each written `<name>.json` parses with a `metrics` list.

The read needs a Unified Login connection and the permission `instagram_manage_insights`; for an account you own, App Review is not needed.

- An old-method (Instagram Login) token is refused before any call: it needs a Unified Login account with `instagram_manage_insights` (sign in again with `facet auth login instagram` using Unified Login).
- A carousel (`CAROUSEL_ALBUM`), or a media whose product type has no insights, is refused before any insights call (`insights are not available for it`).
- An unknown media id or a story older than 24 hours returns Meta's own message, scrubbed of the token.
- On a permission error, the message names `instagram_manage_insights` and says to add it to the configuration and sign in again with `facet auth login instagram`. The token never appears in any output or record.

## Checking setup with `doctor`

```sh
facet doctor instagram
facet doctor instagram --full
```

- The quick check confirms that `access-token`, `token-expires-at` and the five `storage-*` secrets are stored. On an account connected with Unified Login the five `storage-*` checks pass when they are unset, because a video-only piece with no cover needs none; they say the secrets are needed for images, covers and old-method accounts. A unified token with no expiry passes `token-expires-at` as "the token does not expire". It also reports `client-id` and `client-secret`: each passes when stored, passes as optional when an `access-token` is stored, and fails with the `facet auth login instagram` fix when no token is stored either. A missing secret otherwise fails with the `facet secret set instagram <name>` command that stores it.
- The full check also reads the account: through the assigned accounts for a unified connection (passing when at least one account is assigned), and through the account read, passing only for a business or creator account, for an old-method connection.

`doctor` does not require `instagram_manage_insights`.
