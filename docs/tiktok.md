# tiktok

User-facing notes for the `tiktok` package (`tiktok.post`), which uploads one local video or a photo set to the lab's TikTok account inbox as a draft through the Content Posting API and reads its publish status back.

## Inputs and drafts

`tiktok.post` accepts:

| Input | Type | Required | Notes |
| --- | --- | --- | --- |
| `caption` | string | yes | Text the user pastes in the TikTok app; the inbox flow takes no caption |
| `video` | path | no | One local MP4, WebM, or MOV file (up to 4 GiB), resolved relative to the piece; refused together with `photos` |
| `photos` | array | no | Photo URLs (`{ url = "https://..." }`) on a domain the TikTok app has verified; refused together with `video` |

Exactly one of `video` and `photos` must be set.

- `facet run <piece> --dry-run` validates inputs locally without network calls, sets `account = "@not-read"`, and warns that drafts land in the inbox and that the caption must be pasted in the TikTok app. The dry run needs no credentials: each missing secret (`client-key`, `client-secret`, `access-token`, `refresh-token`) adds a warning of the form `secret <name> is not set; run facet secret set tiktok <name>`, and the preview uses the documented video and photo limits with no network call.
- A real run uploads video chunks (or submits photo URLs) and records a receipt with `state = "draft"` and one `{ id, url }` entry holding TikTok's `publish_id`.
- `verify` reads `/v2/post/publish/status/fetch/` for the receipt's first `publish_id` and, while TikTok reports `PROCESSING_UPLOAD` or `PROCESSING_DOWNLOAD`, polls again after `2`, `4`, `8`, `16` s and then every `30` s up to `180` s total:
  - `SEND_TO_USER_INBOX` passes with `state = "draft"`.
  - If TikTok still reports `PROCESSING_UPLOAD` or `PROCESSING_DOWNLOAD` after `180` s, `verify` answers `state = "processing"` (keeping the `publish_id` in the receipt so `facet check` can re-verify later without a new upload); a draft may stay `processing` for a few minutes past that wait.
  - `FAILED` fails verification with `TikTok reports the upload failed: <reason>` (when TikTok provides a `fail_reason`, or `TikTok reports the upload failed` without one); any other status fails with `the draft is not in the inbox yet: <status>`.

## Authentication scopes and `user_info` fallback

`facet auth tiktok` authorizes with the `user.info.basic` and `video.upload` scopes (plus an optional `redirect-uri` defaulting to `http://127.0.0.1:8080/callback/`) and stores `access-token`, `refresh-token`, and `open-id` alongside `client-key` and `client-secret`.

In TikTok API v2, `/v2/post/publish/creator_info/query/` requires the Direct Post `video.publish` scope rather than `video.upload`, so tokens authorized only for inbox uploads (`user.info.basic` + `video.upload`) receive `scope_not_authorized` from `creator_info`. Both `run` and `doctor --full` treat `scope_not_authorized` from `creator_info` as expected for inbox-upload tokens and fall back to `/v2/user/info/`:

- **During `facet run`**: the runner reads `/v2/user/info/` first (refreshing an expired token once) and then calls `/v2/post/publish/creator_info/query/`.
  - When `creator_info` returns a `creator_username`, the receipt records `post.account` as `@<handle>` and `post.posts[0].url` as `https://www.tiktok.com/@<handle>`.
  - When `creator_info` returns `scope_not_authorized`, the runner falls back to `user_info`'s `display_name` (or `open_id` if `display_name` is empty) for `post.account`, and records `"https://www.tiktok.com/"` for `post.posts[0].url` so a display name without `@` does not produce a broken profile URL. The run fails only if both `display_name` and `open_id` are empty, or if `creator_info` returns a different error.

## Checking setup with `doctor`

```sh
facet doctor tiktok
facet doctor tiktok --full
```

- At `quick` depth, `doctor` checks the vendored client import and all five stored secrets (`client-key`, `client-secret`, `access-token`, `refresh-token`, `open-id`).
- At `--full` depth, `doctor` verifies the live session with `/v2/user/info/` (refreshing once if expired) and then queries `/v2/post/publish/creator_info/query/`:
  - When `creator_info` returns `scope_not_authorized`, the `session` check passes (`ok = true`) with `signed in as <name> (inbox upload)` (using `display_name` or `open_id`).
  - When `creator_info` succeeds with a creator handle, the `session` check passes with `signed in as <nickname> (@<handle>): the video.upload scope was granted`.
