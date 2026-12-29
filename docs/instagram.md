# instagram

The `instagram` package publishes an image, a reel or a carousel to an Instagram professional account through the Instagram API with Instagram Login. It is experimental: the commands and the receipt may change before a stable release.

Before a post goes out, facet shows it and asks for an explicit OK. After the send, facet reads the post back through its permalink.

## Requirements

- An Instagram professional account, business or creator. Personal accounts cannot publish through the API.
- A Meta app of type **Business**, with the **Instagram** product added. In its **API setup with Instagram login** section, the account must be added to the app.
- The permissions `instagram_business_basic` and `instagram_business_content_publish` on the app.
- For an account you own, Standard Access is enough. App Review is not needed.
- A private S3-compatible bucket for staging the media (see [Storage](#storage)).

## Sign-in

The first sign-in connects the account with your own Meta app. In your own terminal, in this order:

1. Create a Meta app of type **Business** in the Meta App Dashboard (developers.facebook.com/apps), add the **Instagram** product, and open **Instagram** > **API setup with Instagram login**.
2. Under **3. Set up Instagram business login**, open **Business login settings** and copy the **Instagram App ID** and the **Instagram App Secret**. They are not the Meta app's own ID and secret. Store them; facet reads each value from a hidden prompt, so it never appears on the command line:

   ```sh
   facet secret set instagram client-id
   facet secret set instagram client-secret
   ```

3. In the same **Business login settings** panel, add the OAuth redirect URI `http://127.0.0.1:8080/callback/`, character for character. Nothing needs storing: that URI is the default `redirect-uri`.
4. Add the lab's Instagram account to the app (**Instagram** > **API setup with Instagram login** > **Add account**) and accept the invitation from the Instagram account. The account must be professional, business or creator, with the permissions `instagram_business_basic` and `instagram_business_content_publish`. For an account you own, Standard Access is enough and App Review is not needed.
5. Run the sign-in:

   ```sh
   facet auth login instagram
   ```

   It opens the browser at Meta's authorize page, you approve, and the sign-in stores the long-lived `access-token` and its expiry `token-expires-at`.

If the panel refuses to save the http address, register an https address you own instead, store it, and run the same command:

```sh
facet secret set instagram redirect-uri
facet auth login instagram
```

The command then asks you to paste the full address the browser ended on. The page behind that address does not need to exist; the address bar is what is copied.

Meta issues a long-lived token that lasts 60 days. Renew it with the same command before the 60 days pass:

```sh
facet auth login instagram
```

The renewal replaces the stored token in place and stores its new expiry as `token-expires-at`, and it needs neither `client-id` nor `client-secret`. `facet doctor instagram` warns when less than 10 days remain. If Meta refuses the renewal, the stored token stays as it was; remove it with `facet secret rm instagram access-token` and run `facet auth login instagram` again, or generate a fresh token by hand in the App Dashboard as below.

As an alternative, generate the token by hand under **Instagram** > **API setup with Instagram login** > **Generate access tokens** and store it with `facet secret set instagram access-token`. The renewal keeps accepting a token generated this way.

## Storage

Instagram does not accept uploaded files. It reads each image or video from a URL, so the media must sit in a bucket that Instagram can reach for a short time. Any S3-compatible storage works. The example below uses Cloudflare R2.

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

If facet cannot delete a staged object, the run's receipt carries a warning that names the object, such as `could not delete facet/<name>: the object remains in the bucket`. The object is still in your bucket and you can delete it by hand, or let the 1-day rule remove it. Its address stops working after the hour, and the post does not depend on it.

## Posting an image, a reel or a carousel

`instagram.post` takes two inputs: a `caption` and a `media` array. The media decides the shape:

| Shape | Media | Notes |
| --- | --- | --- |
| Image post | One image | Needs `alt` text, at most 1000 characters. |
| Reel | One `.mp4` or `.mov` video | The `alt` is not sent. |
| Carousel | Two to twenty items, images or videos in any mix | Published in the order given. The same file may appear more than once. |

The `caption` is at most 2200 characters and at most 30 hashtags. Each `path` in `media` is resolved relative to the piece.

### Image rules

- facet converts each image to JPEG on your machine, in a temporary folder. PNG, WebP, JPEG and BMP are accepted; anything else is refused before any upload.
- facet never crops. An image whose aspect ratio is outside 4:5 to 1.91:1 is refused, and so is a file over 8 MB.
- In a carousel, Instagram itself crops every image to the aspect ratio of the first one. facet warns about this in the preview.

### Video rules

- A video must be MP4 or MOV, at most 300 MB.
- Instagram checks the codec, the duration and the frame rate. If one does not fit, Instagram's own message is shown in the run's output.

### Preview and OK

```sh
facet run instagram.post --dry-run
```

`--dry-run` validates the caption and the media, converts the images, and shows the post. It sends nothing and uploads nothing, and it does not call Instagram. Its warnings name the shape, the number of objects that will be staged, and, for a carousel, the cropping Instagram applies. An image or video whose record marks it as generated by a model also gets a warning that the post will be marked as AI-generated.

```sh
facet run instagram.post
```

A real run shows the same preview and asks for your explicit OK. After the OK, facet:

1. reads the account and its publishing limit from Instagram,
2. stages each file in the private bucket,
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

## Checking setup with `doctor`

```sh
facet doctor instagram
facet doctor instagram --full
```

- The quick check confirms that `access-token`, `token-expires-at` and the five `storage-*` secrets are stored, and that the token lasts more than 10 days. It also reports `client-id` and `client-secret`: each passes when stored, passes as optional when an `access-token` is stored because renewal does not need it, and fails with the `facet auth login instagram` fix when no token is stored either. A missing secret otherwise fails with the `facet secret set instagram <name>` command that stores it.
- The full check also reads the account and passes only for a business or creator account.
