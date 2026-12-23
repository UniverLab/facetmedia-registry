---
name: youtube
description: Upload one video to the lab's YouTube brand channel through the YouTube Data API, private by default, with a read-back check.
---
# youtube

`youtube.upload` uploads one video to the lab's YouTube brand channel and
reads it back. Videos reach YouTube through the Data API, with no browser
automation. Uploads land private by default so the user can publish them with
one click. The capability sets the synthetic-media disclosure from facet's
provenance of the source video: a piece can force it on, but a generated
source cannot turn it off. Unverified API projects can upload public or
unlisted videos; uploads have their own quota.

`youtube.edit` corrects a video already published on the channel without
uploading it again: its title, description, tags, thumbnail, playlist
membership and captions. Its id, watch URL or Shorts link names the video, and only the
named fields change, so the address, views and comments stay. Use it for a
typo or a missing tag instead of deleting the video. Its dry run shows each
field as old to new and writes nothing; every edit needs the
`youtube.force-ssl` permission, and the owner repeats `facet auth login
youtube` when the dry run says it is missing.

## When to use

- When the lab publishes a video or a Short to its brand channel from facet,
  with the metadata, privacy, category, tags and a made-for-kids answer set in
  the piece.
- When a dry run must come first: `facet run <piece> --dry-run` shows the
  metadata as it will be sent, the privacy and the synthetic flag, warns when
  a title or description exceeds the limits, and warns when a vertical video
  no longer than 180 s will become a Short. It sends nothing.
  The dry run needs no credentials.
- When an optional thumbnail should be attached after the upload.
- When another network or another YouTube action is asked for, leave this
  package alone: it only uploads one video and reads it back. It never manages
  playlists, captions, live streams, comments or
  analytics.

Craft the upload for YouTube itself: lead with a concrete hook in the
title and the opening of the description, keep the voice direct, and
skip generic AI clichés and artificial single-sentence line breaks.
When repurposing one source story across networks, adapt it into a
video-first shape with a strong title and description rather than
copying identical text everywhere.

## Pieces

```toml
capability = "youtube.upload"

[inputs]
video = "banco.mp4"
title = "La escuadra del laboratorio"
description = "La escuadra de aluminio recién salida del banco de trabajo."
tags = [{ tag = "taller" }, { tag = "escuadra" }]
category = "28"
privacy = "private"
publish-at = "2026-12-31T20:00:00Z"
made-for-kids = false
thumbnail = "portada.jpg"
notify-subscribers = true
```

`video` is the file to upload. `title` holds at most 100 characters and
`description` at most 5000. `tags` is an optional list of tag objects, each with a `tag` string. `category`
is the numeric `categoryId` string from YouTube's fixed category table.
`privacy` is `private`, `unlisted` or `public` and defaults to `private`.
`publish-at` is optional: an ISO 8601 UTC time ending in `Z` at which YouTube
publishes the video. It only works on a `private` upload — the video uploads
private and YouTube publishes it at that time. `made-for-kids` is required
with no default. `thumbnail` is optional and is
uploaded after the video. `notify-subscribers` defaults to `true`. `synthetic`
defaults to `false`; facet's provenance of the source video always discloses a
generated source even when this is `false`.

`language` names the title/description language and `audio-language` the spoken
audio, both as tags such as `es`; a bad tag is refused in the dry run. `playlist`
is the id of an existing playlist of the signed-in channel; a missing or foreign
one is refused, never created. `captions` is an `.srt`/`.vtt` file with its
`captions-language` (`examples/upload-es.toml` with `examples/subs.es.srt`):

```toml
language = "es"
audio-language = "es"
playlist = "PLxxxxxxxxxxxxxxxx"
captions = "subs.es.srt"
captions-language = "es"
```

`playlist` and `captions` need `youtube.force-ssl`; when the sign-in does not hold
it the dry run and doctor name `facet auth login youtube` for the owner to repeat. A piece naming neither keeps working with the sign-in the owner already has: uploads, verify and doctor do not need the new permission.

The bundled `examples/upload.toml` is the same shape with its clip beside it;
`examples/scheduled.toml` adds a `publish-at` time, and `examples/upload-es.toml`
is the Spanish piece above with `examples/subs.es.srt`. Dry-run one with
`facet run upload.toml --dry-run` from that folder; it sends nothing.

## Authentication

The agent never handles a secret: it never asks the user to paste one into the
conversation, and it never runs `facet secret set` or `facet auth` with a
value. The guided way to connect is `facet auth login youtube`: it walks the
user through every secret below and opens the browser sign-in where needed. In
a non-interactive shell, connecting the account is the user's own work in their
own terminal instead, one `facet secret set` fallback command per typed secret,
in this order:

1. The user creates their own Google Cloud project (or chooses an existing
   one) in the Google Cloud Console and enables the **YouTube Data API v3** for
   it. Each person registers their own app because the OAuth client is theirs,
   not facet's.
2. The user configures the **Google Auth Platform** for the project: under
   **Branding** they fill the app name, a support email and a contact; under
   **Audience** they choose **External** and add their own Google account as a
   test user. An account that is not Google Workspace can only use the
   External audience, and that is the expected choice, not an error.
3. The user creates an OAuth client of type **Desktop app** under **Clients**
   (https://console.cloud.google.com/auth/overview)
   and stores the two client values the manifest declares, one command
   each, typed in their own terminal — each command reads the value from a
   hidden prompt, so it never rides a command line:
   `facet secret set youtube client-id` and
   `facet secret set youtube client-secret`.
4. The user publishes the app to production and then runs
   `facet auth login youtube` in their own terminal. It opens the
   installed-app sign-in on a loopback port and stores the refresh token and
   client details through facet's secrets store. At sign-in the user must pick
   the **brand channel** that will receive the uploads, not a personal channel.
   While an external app stays in Testing, its refresh token expires after 7
   days. An unverified app shows Google's "not verified" screen at sign-in,
   which the owner of the app accepts for their own account.
5. The user confirms with `facet doctor post --full`: it reports which channel
   the token belongs to (title and handle) and whether the refresh token still
   works, so an upload never lands on an unexpected channel.

Usual failures: `client-id is not stored`, `client-secret is not stored` or
`refresh-token is not stored` means a step was skipped — store the client
values and run `facet auth youtube` again. A refresh token that stops working
after a few days means the OAuth consent screen was left in **Testing**; move
it out of Testing and run `facet auth youtube` again. If the doctor or the
upload shows the wrong channel, sign in again and pick the brand channel at the
account chooser. When a playlist or captions field fails with a missing
permission, repeat `facet auth login youtube` and pick the brand channel again.
A thumbnail upload that fails on an unverified channel keeps
the video and the receipt and adds a warning; verify the channel in YouTube
Studio to enable custom thumbnails. Quota errors mean the daily upload quota is
exhausted.

## Judging the result

The dry run answers one entry with the rendered text (title and description),
the `account` as `@not-read` (it sends nothing), the media paths, `warnings`
and `cost` (null), plus group lines with the privacy, synthetic flag,
made-for-kids answer, category, tags and notify-subscribers choice. Read the
warnings before confirming: an over-long title or description, or a vertical
video no longer than 180 s that will become a Short, is reported here.

A real run answers the receipt's `post` object — network `youtube`, the
channel account, state `private` or `published` (public or unlisted), one
`{id, url}` entry and `cost` null — and facet writes the receipt. If a
thumbnail upload fails the video and receipt are kept and a warning is added.

`verify` reads the video back and checks that it exists, that its privacy
matches the receipt, and that processing did not fail or reject it.

`preview` writes the post schema's preview beside the receipt: the title and
description in `posts[0].text`, the state from the receipt, network `youtube`
and the channel account.

## Pitfalls

- **Private by default.** Uploads land private unless the piece sets
  `privacy` to `unlisted` or `public`; publish from YouTube when ready.
- **Scheduled releases need a private video.** `publish-at` takes an ISO
  8601 UTC time with a trailing `Z` and only works with `privacy` set to
  `private`; the video uploads private and YouTube publishes it at that time.
- **Made for kids is required.** The piece must answer `made-for-kids`
  explicitly; there is no default.
- **Synthetic media follows provenance.** A generated source always discloses
  synthetic media; `synthetic = true` can force disclosure on, but cannot turn
  it off for a generated source.
- **Pick the brand channel.** At sign-in choose the brand channel; confirm it
  with `facet doctor post --full` so an upload never lands on an unexpected
  channel.
- **Testing consent screens expire.** A refresh token from an app left in
  Testing stops working after a few days; move the consent screen out of
  Testing.
- **Thumbnails need a verified channel.** A failed thumbnail upload keeps the
  video and receipt and adds a warning instead of failing the send.
- **Never re-send a receipt.** A real upload is not retried over an existing
  receipt; removing a receipt to force one risks a duplicate upload.

Sources for these rules, with their licences, are in
`skill/references/sources.md`.
