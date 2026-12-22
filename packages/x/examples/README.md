# The example files in this folder

- `banco.png` is a 64x48 placeholder still. It travels with this example so
  the piece validates and dry-runs alone; replace it with the bench photo
  before a real send.
- `thread.toml` is the piece: a two-post thread whose first post carries
  the still with alt text and whose second replies with the catalogue
  link, which raises that post's price. Dry-run it with
  `facet run thread.toml --dry-run`; it sends nothing.
- `repost.toml` is the piece: a quote repost naming the target by URL
  with a comment riding above it. Dry-run it with
  `facet run repost.toml --dry-run`; it sends nothing.
