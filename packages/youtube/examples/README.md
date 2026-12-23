# The example files in this folder

- `banco.mp4` is a small placeholder clip copied from the repository test
  fixtures. It travels with this example so the piece validates and dry-runs
  alone; replace it with the real video before an upload.
- `upload.toml` is the piece: one video with its metadata, uploaded private by
  default. Dry-run it with `facet run upload.toml --dry-run`; it sends nothing.
- `scheduled.toml` is the same piece with `publish-at` set: the video uploads
  private and YouTube publishes it at that UTC time.
- `upload-es.toml` is a Spanish piece: `language` and `audio-language` are `es`,
  and `subs.es.srt` is its captions file, `captions-language = "es"`. Dry-run it
  with `facet run upload-es.toml --dry-run`; it sends nothing.
- `edit.toml` corrects a published video: its id or watch URL, a new title and tags. Dry-run it with `facet run edit.toml --dry-run`; it reads the video and sends nothing.
