---
name: tiktok
description: Send one video or a photo set to the lab's TikTok account inbox as a draft, then read its publish status back.
---
# tiktok

`tiktok.post` sends one video or a photo set to the lab's TikTok account
inbox as a draft and reads its publish status back. Uploads go through
the Content Posting API with no browser automation: a local video file
uploads in chunks, a photo set is pulled by TikTok from URLs the app
owns. Every draft waits in the app's inbox for the user to finish it
with one tap. TikTok keeps no caption on an inbox draft, so the piece's
`caption` is what the user should paste in the app: it rides the dry
run, the receipt's preview and these instructions.

## When to use

- When the lab sends a video or a photo set from facet to its TikTok
  account, as a draft the user finishes in the app — with the dry run
  first: `facet run <piece> --dry-run` checks the video against TikTok's
  format and size limits, shows what will land in the inbox, and warns
  that photo URLs must ride a domain the TikTok app verified. It sends
  nothing and touches no network.
  The dry run needs no credentials.
- When the piece carries one local video (`video`, MP4, WebM or MOV, at
  most 4 GiB) or a photo set (`photos`, each a `url` on a verified
  domain over https with no redirect) — exactly one of the two, never
  both, never neither.
- When another network or another TikTok action is asked for, leave this
  package alone: it only sends inbox drafts. It sends videos and photo
  sets to the account's inbox as drafts, never posts directly and never
  publishes in public; the person finishes and publishes the draft
  inside TikTok. TikTok's Content Sharing Guidelines
  (https://developers.tiktok.com/doc/content-sharing-guidelines, last
  updated November 30, 2026) state that content posted by an unaudited
  client — one that has not passed the Direct Post audit — is restricted
  to private viewing, `SELF_ONLY`; that an unaudited client can allow up
  to 5 users to post in a 24 hour window; and that every account using
  the client must be private at the time of posting. To make a post
  public, the account owner first switches the account to public and
  then sets the post to "Everyone" in TikTok. It never schedules, never
  touches comments or analytics.

Craft the draft for TikTok itself: lead with a concrete hook in the
first two seconds of the video or the opening of the caption, keep the
voice direct, and skip generic AI clichés and artificial
single-sentence line breaks. When repurposing one source story across
networks, adapt it into a short vertical video or photo-native draft
rather than copying identical text everywhere.

## Pieces

```toml
capability = "tiktok.post"

[inputs]
caption = "La escuadra del laboratorio, recién salida del banco. #taller"
video = "banco.mp4"
```

`caption` is required and holds the text the user pastes in the app.
`video` is the file to upload, resolved relative to the piece. A video
draft carries only the video: the caption, cover, AI-generated label and
comment settings do not travel in a draft, so the user sets them in
TikTok when they finish the post. A photo set replaces the video with
one table per URL. A photo draft carries the optional `title` (at most
90 UTF-16 units) and `description` (at most 4000) with the upload, so
they appear in TikTok's editing flow; a missing description is the
caption, and a missing title stays empty. The user sets the rest in the
app:

```toml
capability = "tiktok.post"

[inputs]
caption = "La escuadra, paso a paso."

[[inputs.photos]]
url = "https://fotos.univerlab.org/taller/escuadra-1.jpg"

[[inputs.photos]]
url = "https://fotos.univerlab.org/taller/escuadra-2.jpg"
```

A piece with only a caption still works: for a photo draft the caption
is sent as the description, for a video draft it is delivered for
copying. Add `title` and `description` to a photo piece to set them:

```toml
capability = "tiktok.post"

[inputs]
caption = "La escuadra, paso a paso."
title = "Taller de primavera"
description = "La escuadra del laboratorio, paso a paso."
```

The bundled `examples/inbox.toml` is the video shape with its clip
beside it; dry-run it with `facet run inbox.toml --dry-run`.

## Authentication

The agent never handles a secret: it never asks the user to paste one
into the conversation, and it never runs `facet secret set` or
`facet auth` with a value. The guided way to connect is `facet auth login tiktok`:
it walks the user through every secret below and opens the browser sign-in
where needed. In a non-interactive shell, connecting the account is the user's
own work in their own terminal instead, one `facet secret set` fallback command
per typed secret, in this order:

1. In TikTok for Developers (Manage apps, Connect an app), create the
   lab's app. An organization is highly recommended, not required.
   The Connect an app form asks for an app icon (1024 x 1024, JPEG or
   PNG, up to 5 MB), an app name, a category and a description of up to
   120 characters. Terms of Service and Privacy Policy URLs are required
   and are verified through the portal's URL properties.
2. Add two products to the app: **Login Kit** and the **Content Posting
   API**, and add the **`user.info.basic`** and **`video.upload`**
   scopes. No Direct Post is needed — posting to public needs an audit
   the lab does not have, so the app stays unaudited and all content
   posted by unaudited clients is restricted to private viewing.
3. On the **Desktop** platform, set the redirect URI that `facet auth`
   prints (default `http://127.0.0.1:8080/callback/`). A Desktop
   redirect URI must begin with `http` or `https`, use only `localhost`
   or `127.0.0.1`, include a port, take no query parameters or fragment,
   and be repeated exactly in the authorize and token requests. Then
   copy the client key and client secret from the app's credentials
   (https://developers.tiktok.com/apps).
4. The app has a **Production** tab that must be submitted for review,
   with at least one demo video (which TikTok says may take several days
   to two weeks), and a **Sandbox** tab that allows trying integrations
   without review with up to 10 target accounts added in Sandbox
   settings. Sandbox does not offer the Content Posting API for public
   videos, and all content posted by unaudited clients is restricted to
   private viewing.
   What TikTok's pages do not say: whether the sign-in works for a
   Production app still in Draft, whether Sandbox has its own client
   key and secret, and whether the inbox draft upload works in Sandbox;
   the owner finds these out at first use.
5. For photo sets, the user verifies the domain in the app's URL
   properties (a DNS signature string, per TikTok's domain rules):
   TikTok downloads photos only from a verified domain or URL prefix,
   over https with no redirect.
6. The user runs `facet auth tiktok` in their own terminal. It prints
   the exact redirect URI to register and the PKCE sign-in address, the
   user authorizes the app for the account that will receive the drafts,
   and the token pair plus the open id are stored through facet's
   secrets store.
7. The user confirms with `facet doctor post --full`: it reports which
   account the token belongs to (display name and handle) and whether
   the `video.upload` scope was granted, so a draft never lands on an
   unexpected account.

Usual failures: a pending-draft refusal (`spam_risk_too_many_pending_share`)
means the account already has the maximum of 5 unposted drafts in a
24-hour window: finish or delete drafts in the TikTok app, then retry
later. A photo title or description over its limit is refused in the
dry run. `client-key is not stored` (or any of the five names)
means a step was skipped — store the app values and run
`facet auth tiktok` again. A sign-in that opens the wrong account means
the user authorized a personal account instead of the lab's: run
`facet auth tiktok` again and pick the lab's account. The doctor
reporting that `video.upload` was not granted means the scope request in
step 2 is still pending or was refused: wait for approval, authorize the
scope at sign-in, and sign in again. A photo upload refused with
`url_ownership_unverified` means the photo domain is not verified in the
app: verify it per step 4 and send again. A run refused with
`access_token_invalid` after a long idle means the refresh failed:
sign in again. A video refused for its container or size means the file
breaks TikTok's format or 4 GiB limit: convert or trim it and send
again.

## Judging the result

The dry run answers one entry with the caption as `text`, the `account`
as `@not-read` (it sends nothing), the media paths or URLs, `warnings`
and `cost` (null), plus group lines naming that the piece lands in the
inbox as a draft and that the caption must be pasted in the app. The
entry's warnings say what travels: a video warns that the caption, cover,
AI-generated label and comment settings do not travel in a draft; a photo
set says which of title and description travel with the upload and that
the rest is set in the app. Every entry also names the pending-draft cap
of 5 per 24 hours. Read the warnings before confirming: a video over the
size limit, a photo set on an unverified domain, a title or description
over its limit, or a missing caption is reported here.

A real run answers the receipt's `post` object — network `tiktok`, the
account handle, state `draft`, one `{id, url, text}` entry with TikTok's
`publish_id`, the account's profile URL (a draft has no URL of its own)
and the caption as `text` to paste, and `cost` null — plus
`warnings` inside the post stating what the draft carries and what the
person still sets in the app, so the receipt keeps them, and facet writes
the receipt. A photo URL
TikTok refuses fails the run with TikTok's reason before anything lands.

`verify` polls the publish status for up to three minutes while TikTok
reports `PROCESSING_UPLOAD` or `PROCESSING_DOWNLOAD`, and passes when
TikTok reports `SEND_TO_USER_INBOX`: the draft reached the inbox. The
draft may stay `processing` for a few minutes after upload — if it is
still `processing` after the three-minute wait, `verify` returns
`processing` and `facet check` confirms it later; a `FAILED` status
fails verification with TikTok's `fail_reason`.

`preview` writes the post schema's preview beside the receipt: the
caption in `posts[0].text`, the profile URL, state `draft`, network
`tiktok` and the account, with a summary saying the draft waits in the
inbox and the caption must be pasted in the app.

## Pitfalls

- **Inbox only, never public.** Drafts wait in the app's inbox; direct
  posting to public needs an audit the lab does not have.
- **The caption rides nowhere on a video.** The inbox flow takes no
  caption for a video: the user pastes the piece's caption in the app,
  and sets the cover, AI-generated label and comment settings there too.
- **Photo titles and descriptions travel.** They go with the photo
  upload within TikTok's limits; the caption is the description when none
  is given.
- **The pending-draft cap.** An account holds at most 5 unposted drafts
  in a 24-hour window; a full inbox refuses the upload.
- **The receipt URL is the profile.** A draft has no URL of its own, so
  the receipt cites the account's profile URL until the user posts it.
- **Photos need a verified domain.** TikTok downloads photo URLs only
  from a domain or URL prefix the app verified, over https.
- **Pick the lab's account.** At sign-in choose the account that will
  receive the drafts; confirm it with `facet doctor post --full` so a
  draft never lands on a personal account.
- **Never re-send a receipt.** A real upload is not retried over an
  existing receipt; removing a receipt to force one risks a duplicate
  draft.

Sources for these rules, with their licences, are in
`references/sources.md`.
