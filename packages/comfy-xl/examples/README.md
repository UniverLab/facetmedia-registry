# The example files in this folder

- `video-still.png` is copied from `packages/comfy/examples/z-image-turbo/`;
  `watercolor.png` from `packages/comfy/examples/flux2-klein-4b/`. Both are the
  lab's approved stills, copied so each example runs alone.
- `clip.toml`, `edit.toml`, `own-flow.toml`, `restore.toml` and
  `restore-clip.toml` are the pieces. `still`, `edit` and `clip` need a 24 GB
  card; `restore` and `restore-clip` (SeedVR2) require at least 18 GB VRAM
  (8 GB cards cannot run them; fall back to RelayVSR X2). `clip.mp4` is copied
  from `tests/fixtures/clip.mp4` so `restore-clip.toml` runs alone.
