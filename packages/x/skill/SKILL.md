---
name: x
description: Post text, images, video and threads to the lab's X brand account through the X API v2, with the cost shown before the send and a read-back.
---
# x

`x.post` sends one post or a thread to the lab's X brand account and
reads it back. It is the lab's second publish package (user decision,
2026-11-17): X is pay per use, so every dry run shows the cost of each
post before it goes out — a post costs $0.015, a post carrying a URL
costs $0.200, reading the thread back costs $0.005 per post and the
account read at send time costs $0.010 (rates read 2026-11-17, bundled in
`rates.json`). Text alone goes unnoticed, so a post carries the media
facet makes, and a thread can tell a longer story. X keeps no drafts
through the API: every post it accepts is public.

`x.repost` reposts one post by id or URL and reads it back: a plain
repost with no comment, or a quote when a comment rides along. It shows
the same cost before the send — a repost costs $0.015, a quote carrying
a URL costs $0.200, reading the repost back costs $0.005 and the account
read at send time costs $0.010 (rates read 2026-11-17, bundled in
`rates.json`).

## When to use

- When the lab publishes from its brand account: a post with the media
  facet made, or a thread when one post cannot hold the story — with the
  dry run's cost read first, because a link costs about thirteen times a
  text-only post.
- When the piece must carry images (up to four per post, each with alt
  text), one video, or one GIF — never more than one of those on the
  same post, because a post carries a single media slot.
- When a dry run must come first: `facet run <piece> --dry-run` renders
  every post, counts its weighted length the way X does (every URL counts
  as 23 characters, emoji and CJK count twice), prices every post, the
  read-back and the account read item by item with the date the rates
  were read, and warns when a URL raises a post's price.
  The dry run needs no credentials.
- When another network is asked for, leave this package alone: it only
  speaks X. It never schedules, deletes or touches DMs, and only reads
  its own last 5 posts to recover a plain repost id.
- When the lab amplifies another post instead of writing its own: a
  plain repost names the target by id or URL, a quote adds a comment of
  at most 280 weighted characters counted the same way. A plain repost
  whose answer holds no id is found with one lookup of up to 5 recent
  posts — a repost older than that is not found.

Craft the post for X itself: lead with a concrete hook in the opening
line or the first post of a thread, keep the voice direct, and skip
generic AI clichés and artificial single-sentence line breaks. When
repurposing one source story across networks, adapt it into a concise
X thread; avoid placing a URL in the post text when possible because a
URL raises the post cost, and show the link in media or a follow-up
post when that fits the piece.

## Pieces

```toml
capability = "x.post"

[[inputs.posts]]
text = "La escuadra del laboratorio, recién salida del banco. #taller"

[[inputs.posts]]
text = "El plano queda en el catálogo https://univerlab.org/catalogo/escuadra"

[[inputs.images]]
post = 1
path = "banco.png"
alt = "La escuadra de aluminio sobre la mesa, con sus dos agujeros a la vista."
```

`posts` holds the thread in order, at least one; every post after the
first is sent as a reply to the previous one, so the app shows one
thread. `text` is required and holds at most 280 weighted characters:
most characters count once, emoji and CJK count twice, and every URL
counts as 23 whatever its length. X detects the language itself.

`images` names the posts each image attaches to by 1-based position.
`path` is resolved relative to the piece, `alt` is required — an image
without alt text is refused. `video` on a post replaces images: one
video per post, never images and a video together; `gif` is the same
slot: one GIF per post, never images and a GIF together, never video and
a GIF together.

The bundled `examples/thread.toml` is the same shape with its still
beside it; dry-run it with `facet run thread.toml --dry-run`.

```toml
capability = "x.repost"

[inputs]
target = "https://x.com/univerlab/status/1900000000000000001"
comment = "El banco, visto de cerca."
```

`target` is required: the post id or its x.com / twitter.com URL.
`comment` is optional and holds at most 280 weighted characters:
absent means a plain repost of the target, present means a quote of the
target carrying that comment.

The bundled `examples/repost.toml` is the same shape; dry-run it with
`facet run repost.toml --dry-run`.

## Authentication

The agent never handles a secret: it never asks the user to paste one
into the conversation, and it never runs `facet secret set` or
`facet auth` with a value. The guided way to connect is
`facet auth login x`: it walks the user through every secret below and
opens the browser sign-in where needed. In a non-interactive shell,
connecting the account is the user's own work in their own terminal
instead, one `facet secret set` fallback command per typed secret, in
this order:

1. The user creates the lab's own developer app in the Developer
   Console (developer.x.com), one app for the brand account, and loads
   credits in the same Console: X is pay per use, and a run with no
   credits is refused.
2. The user opens the app's **User authentication settings** and sets
   **App permissions** to **Read and write** and **Type of App** to
   **Web App, Automated App or Bot** (confidential client), with the
   posting scopes (`tweet.read`, `tweet.write`, `users.read`,
   `media.write`, `offline.access`). The Client ID and Client Secret are
   the OAuth 2.0 keys shown once in the app's **Keys and Tokens** tab
   (https://console.x.com) — they are saved then.
3. The user registers the **Callback URI / Redirect URL** in the app's
   User authentication settings: `http://127.0.0.1:8080/callback`
   verbatim — specifically `127.0.0.1`, not `localhost`, with no trailing
   slash — plus a valid **Website URL** (the loopback address returns
   the sign-in to the user's own machine).
4. The user stores the two typed secrets, one command each, typed in
   their own terminal — each command reads the value from a hidden
   prompt, so it never rides a command line:
   `facet secret set x client-id` (the app's OAuth 2.0 Client ID), then
   `facet secret set x client-secret` (the app's OAuth 2.0 Client
   Secret).
5. The user runs `facet auth login x` in their own terminal. It opens
   the sign-in address, the user authorizes the app for the brand
   account that will publish the posts, and the access and refresh
   tokens are stored through facet's secrets store.
6. The user confirms with `facet doctor post --full`: it reads the own
   account with a fresh token, reports which account it opens, and
   probes write access with a request the network rejects before
   creating a post. The read costs $0.010; the probe creates nothing.

Usual failures: `client-id is not stored` (or any of the four names)
means a step was skipped — store the app values and run
`facet auth login x` again. A sign-in that opens the wrong account means
the user authorized a personal account instead of the lab's: run
`facet auth login x` again and pick the lab's account. The doctor's
`write` check failing means the posting scopes were not granted at
sign-in: check the app's authentication settings and sign in again. A
run refused with `access_token_invalid` after a long idle means the
refresh failed: sign in again. A refused run with no other change means
the credits ran out: load more in the Console. An access token works
only for the account that authorized the app: tokens made on a personal
account never open the brand account. X showing *"Something went wrong"*
without redirecting back to the terminal usually means the Callback URI
uses `localhost` or does not match `http://127.0.0.1:8080/callback`, or
User authentication settings are missing **Read and write** / **Web App,
Automated App or Bot**.

## Judging the result

The dry run answers one entry per post — rendered `text`, `account`,
`media` paths, `warnings`, `cost` (`{"amount", "currency"}` per post) —
plus the group's own `warnings`, which itemize the run: every post's
price, the read-back's price per post, the account read at send time, the
total, and the date the rates were read. The `account` is `@not-read`
because a dry run sends nothing and spends nothing; a real run reads the
handle. Read the warnings before confirming: an over-long post, an image
over the byte limit, or a URL raising a post's price is a warning here
and a refused or costlier send later.

A real run answers the receipt's `post` object — network `x`, the
account, state `published`, one `{id, url}` per post, `cost` with the
computed total — and facet writes the receipt. `verify` reads every
receipt post back by id with the account's own credentials and checks it
exists, its text matches the piece and its media count matches. X rewrites
URLs to `t.co` and may append a media link, so URLs are left out of the
text comparison; any other difference fails inside the runner with the
post named.

`preview` writes the post schema's preview beside the receipt: `images`
holds every media file's name (empty for a text-only thread) and each
post carries its `text`, `url` and `media` with alt text. The text lives
only there — the receipt keeps just `{id, url}` per post.

A repost dry run answers one entry — the resolved target as `text`
(the comment, or `Repost of <id>` for a plain repost), `account`
`@not-read`, empty `media`, `warnings` and `cost` — plus the group's own
warnings, which itemize the write, the read-back, the account read, the
total and the date the rates were read. A real run answers the receipt's
`post` object with the single repost `{id, url}` and the computed cost.
`verify` reads the repost back and checks it points at the target (and,
for a quote, that its text matches the comment). `preview` writes the
post schema's preview beside the receipt with the comment, or
`Repost of <id>`, as its text.

`facet doctor post --full` states the cost of its own check: the account
read it runs is billed at the bundled user-read rate, $0.010.

## Pitfalls

- **A URL raises the price.** A post carrying a link costs about
  thirteen times a text-only post: check the dry run's itemized cost
  lines before confirming, especially on threads where several posts
  carry links.
- **One media slot per post.** Images, a video and a GIF are three
  shapes of the same slot: the runner refuses a post that combines
  them rather than silently dropping one.
- **Alt text is not optional.** An image without it is refused before
  anything leaves; write what the image shows, not what the post says.
- **280 weighted characters, not 280 characters.** Every URL counts as
  23, emoji and CJK count twice, and an emoji sequence counts once; the
  dry run counts the same way the limit is held.
- **The thread order is the reply chain.** The second post replies to
  the first, the third to the second: reorder the tables and the story
  re-threads. A post may carry no media — a text reply is normal.
- **Every accepted post is public.** X keeps no drafts through the
  API: there is no quiet send. Never re-send a receipt; when a later
  step fails the receipt is kept as `unknown` and the receipt-exists
  rule refuses a second send over it. Removing the receipt to force one
  risks a duplicate thread.
- **A repost points, it does not copy.** `verify` checks the repost
  references the target — a plain repost as `retweeted`, a quote as
  `quoted` — and a quote's text must match the comment.

Sources for these rules, with their licences, are in
`skill/references/sources.md`.
