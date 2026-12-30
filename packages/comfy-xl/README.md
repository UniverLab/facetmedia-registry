# comfy-xl

Stills, reference-guided edits and clips with ComfyUI on a 24 GB GPU:
`facet run comfy-xl.still <piece.toml>` turns each `[[inputs.image]]` entry
into `<name>.png` beside the piece file, `facet run comfy-xl.edit
<piece.toml>` does the same from one reference image, changing it by
instruction, and `facet run comfy-xl.clip <piece.toml>` animates a still
into `<name>.mp4`. All three belong to the **`image`** facet; the first two
write the **`image`** kind and show through the image viewer, the clip
writes the **`video`** kind and shows through the video viewer. A GPU with
24 GB of VRAM is required: about a minute per 1344 × 768 image on z-image.
The 14B clips run in two stages — the high-noise half, then the low-noise
half — measured at seed 7 with every frame looked at and clean: fast
640x384 in 52.4+70.1=122.5 s, normal 640x384 in 200.1+206.4=406.5 s, fast
1280x704 in 251.7+300.4=552.1 s. The `ltx-2.5` clip flow (LTX-2.5
22B, synchronized audio and multishot in one pass) needs 24 to 32 GB of VRAM
(32 GB comfortable; `doctor`'s `ltx_vram` refuses below 24 GB and names
`wan22-i2v-14b`) and is non-commercial above US$10M/yr revenue under the
LTX-2.x Community License; Wan 2.2 stays the Apache-2.0 default.

This package has not yet been run on a 24 GB GPU by the lab: the flows
mirror the official ComfyUI templates, and they ship marked as not yet run
on such hardware. On an 8 GB card, use `comfy` instead.

**AMD Radeon on Linux.** On a native Linux machine with an AMD Radeon card and the amdgpu driver, the server installs PyTorch for ROCm 7.2 from its hashed `rocm.lock` instead of the NVIDIA build. The supported card for now is the RX 7900 XTX class with 24 GB. This package is experimental on AMD. Windows and WSL are not supported, and this path has not been verified on a card yet. AMD does not test the pytorch.org ROCm wheels the lock uses (torch 2.14.1); its official PyTorch for Radeon is 2.9.1 for ROCm 7.2.1 from repo.radeon.com, pinned in the unused `rocm-official.lock`.

ComfyUI is the lab's own tool and facet treats it as an `[engine.server]`:
`facet pull comfy-xl` clones the pinned revision
`3c1b7a17fdf239d35ce98cc777756f572d089795` into the facet home, builds its
venv from its `requirements.txt`, and downloads the eighteen models next to
it. For the duration of a verb facet starts
`main.py --listen 127.0.0.1 --port <free> --disable-pinned-memory`; the
runner reaches it through `FACET_SERVER_URL`. Nothing is installed globally.

## Piece format

The fields below are what `facet describe comfy-xl.still --json` reports.

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `image` | array | yes | — | at least one entry; each writes one PNG |
| `image[].name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; the asset base name |
| `image[].prompt` | string | yes | — | English; illustration, backgrounds or mood only |
| `image[].seed` | integer | yes | — | same seed and prompt give the same image |
| `image[].width` | integer | no | `1344` | 64 to 2048, a multiple of 64 |
| `image[].height` | integer | no | `768` | 64 to 2048, a multiple of 64 |
| `image[].steps` | integer | no | flow default | sampling steps, at least 1; the flow's own is 25 |
| `image[].cfg` | number | no | flow default | classifier-free guidance, at least 0; the flow's own is 4 |
| `image[].sampler` | string | no | flow default | sampler name; the flow's own is `res_multistep` |
| `image[].scheduler` | string | no | flow default | scheduler name; the flow's own is `simple` |
| `image[].shift` | number | no | flow default | model sampling shift, at least 0; the flow's own is 3 |
| `workflow` | enum | no | — | `"z-image"`; the one still flow, used when omitted |
| `flow` | path | no | — | own flow file beside the piece; exclusive with `workflow` |

```toml
[inputs]
image = [
  { name = "video-still", prompt = "Misty pine forest at dawn, soft volumetric light through the trees, muted teal and amber palette, large empty area of fog on the left", seed = 11 },
]
```

An unknown key in an entry — or in the piece's `[inputs]` — fails piece
validation with `invalid_input`.

## Edits

`comfy-xl.edit` iterates an image instead of rerolling it: exactly one
`source` reference image for the whole piece, at the `[inputs]` level, then
one instruction per entry. Each `[[inputs.image]]` entry carries its own
`name`, `seed`, `width`, `height` and `prompt`, and never an `image` key —
piece validation refuses one there. A clip is the opposite: it takes no
`source`, and `image` sits inside each entry as that clip's first frame. The
edit is **guided by reference image, no denoise slider.** It is
reference-guided, not strength-guided. Editing keeps the framing and the
character and changes what the instruction says: a new material, another
palette, a different mood.

The fields below are what `facet describe comfy-xl.edit --json` reports.

Omitting `width` and `height` keeps the source's aspect at the flow's
pixel count; a pair more than 5 % off it is refused, so crop the source
first for another framing.

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `source` | path | yes | — | reference image, relative to the piece; missing fails `invalid_input` |
| `image` | array | yes | — | at least one entry; each writes one PNG |
| `image[].name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; the asset base name |
| `image[].prompt` | string | yes | — | English instruction describing the edit |
| `image[].seed` | integer | yes | — | same seed, prompt and reference give the same image |
| `image[].width` | integer | no | source aspect | 64 to 2048, a multiple of 64 |
| `image[].height` | integer | no | source aspect | 64 to 2048, a multiple of 64 |
| `image[].steps` | integer | no | flow default | sampling steps, at least 1; the flow's own is 40 |

| `image[].cfg` | number | no | flow default | classifier-free guidance, at least 0; the flow's own is 4 |
| `image[].sampler` | string | no | flow default | sampler name; the flow's own is `euler` |
| `image[].scheduler` | string | no | flow default | scheduler name; the flow's own is `simple` |
| `image[].shift` | number | no | flow default | model sampling shift, at least 0; the flow's own is 3.1 |

The entries take the same name, prompt, seed, width, height and sampling
knobs as `still`, so `verify`
and `preview` work unchanged; there is no `workflow` input, because an edit
always uses `qwen-image-edit` (Qwen-Image-Edit-2511, Apache-2.0), but it takes `flow`, an own flow file
beside the piece. The reference is scaled to the entry's
`width`/`height` before it is encoded as the edit latent, uploaded once per
run and guides every entry; a second reference image is a second piece.

```toml
[inputs]
source = "watercolor.png"

[[inputs.image]]
name = "watercolor-print"
seed = 242
width = 1344
height = 768
prompt = "Edit the reference image into a two-color linocut print in deep indigo and warm cream. Preserve the colonial street, the wooden balconies and the framing."
```

## Clips

`comfy-xl.clip` animates a still: each entry carries its own `image`, the
clip's first frame, and a prompt in English that describes what moves. It
writes an MP4, the `video` kind, and is the one capability here for motion
**inside** the frame.

**Draft first.** A camera move over a still — a zoom, a pan, a slow push from
a flat image — belongs to HyperFrames with GSAP: seconds instead of minutes,
and reproducible frame by frame. Reach for Wan only when something inside
the picture has to move: fog advancing, steam rising, water rippling, light
drifting. Even then the motion guidance is narrow: do not spend seven
minutes on a move GSAP draws in one second.

The fields below are what `facet describe comfy-xl.clip --json` reports.

Omitting `width` and `height` keeps the source's aspect at the flow's
pixel count; a pair more than 5 % off it is refused, so crop the source
first for another framing.

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `image` | array | yes | — | at least one entry; each writes one MP4 |
| `image[].name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; the asset base name |
| `image[].image` | path | yes | — | the clip's first frame, relative to the piece |
| `image[].prompt` | string | yes | — | English; describes the movement inside the frame |
| `image[].seed` | integer | yes | — | same seed, prompt and first frame give the same clip |
| `image[].width` | integer | no | source aspect | 64 to 2048, a multiple of 64 |
| `image[].height` | integer | no | source aspect | 64 to 2048, a multiple of 64 |
| `image[].length` | integer | no | `49` | frames at 24 fps: `49` ≈ 2 s, `121` ≈ 5 s |

| `image[].steps` | integer | no | flow default | sampling steps, at least 1; the flow's own is 20 on wan22-i2v-14b, 4 on wan22-i2v-14b-fast and 8 on ltx-2.5 |
| `image[].cfg` | number | no | flow default | classifier-free guidance, at least 0; the flow's own is 5 on wan22-i2v-14b, 1 on wan22-i2v-14b-fast and 1 on ltx-2.5 |
| `image[].sampler` | string | no | flow default | sampler name; the flow's own is `euler` |
| `image[].scheduler` | string | no | flow default | scheduler name; the flow's own is `simple` |
| `image[].shift` | number | no | flow default | model sampling shift, at least 0; the flow's own is 8 on wan22-i2v-14b and 3 on ltx-2.5 |
| `image[].negative` | string | no | flow default | what to keep out of the clip; omitting it keeps Wan's official Chinese negative, and `wan22-i2v-14b-fast` at cfg 1 ignores it |
| `workflow` | enum | no | — | `"wan22-i2v-14b"`, `"wan22-i2v-14b-fast"` for a draft-only clip, or `"ltx-2.5"` (LTX-2.5 22B, synchronized audio, non-commercial above US$10M/yr; 24 to 32 GB VRAM); omitting it uses `"wan22-i2v-14b"` |
| `flow` | path | no | — | own flow file beside the piece; exclusive with `workflow` |

The length must be `4n+1` frames — 49, 121 — because the Wan latent keeps one
frame plus groups of four. The schema cannot express that, so piece validation
accepts any integer; an off-form length reaches ComfyUI and fails the run as
`runner_failed`. The clip is 1280 × 704 at 24 fps.

```toml
[inputs]
workflow = "wan22-i2v-14b"
image = [
  { name = "pine-fog", image = "video-still.png", seed = 51, prompt = "Fog drifting slowly between the pine trees at dawn, soft light rays shifting through the mist, very slow camera push in, calm and quiet, cinematic" },
]
```

Each entry's first frame is uploaded on its own: the runner posts it to
`/upload/image` (the same multipart protocol as an edit) and fills `$image`
with the name the server answers, so one piece can animate several different
stills. The log prints one `<file> uploaded as <name>` line per entry.

The 14B clips always run in two stages on two servers: the first runs the
high-noise half (`unet_high`, `sampler_high`) and saves the latent, then
closes; the second loads `unet_low`, reads the latent, finishes `sampler_low`
and decodes. A flow a person gives through `flow` is not split, and neither
is any other comfy-xl clip flow. The run prints one `stage 1 of 2 (high
noise)` / `stage 2 of 2 (low noise)` line per stage start, and the decode
keeps what the flow has today. Measured at seed 7 with every frame looked at
and clean, 49 frames: fast 640x384 in 52.4+70.1=122.5 s, normal 640x384 in
200.1+206.4=406.5 s, fast 1280x704 in 251.7+300.4=552.1 s.

### Drafts

`workflow = "wan22-i2v-14b-fast"` runs the same two-stage Wan graph with
the two lightx2v 4-step LoRAs, four steps and a CFG of 1, so a clip takes
about half the time. It is a **draft**: halfway through it drifts from the
input image — the light and the composition change — so it is for trying a
movement, never a final render or a piece of an assembly. The runner names
every draft output `<name>-borrador.mp4` and its record carries
`properties.draft = true`, so no draft passes for a final.

## The no-data rule

Images carry image content only: no watermark, no numbers. A prompt that
names any of these whole words, any case, is rejected with `invalid_input`
before anything runs: caption, captions, chart, graph, label, labels, letter,
letters, logo, sign, text, title, word, words. A refused word is refused
even negated ("no text") and inside a phrase ("folded letter"): the pattern
scans the words, not the intent. Digits stay allowed, so "85mm lens" passes.
Text and figures belong in HTML or SVG. This holds for a still prompt, an
edit instruction and a clip's motion prompt: a generated frame carries no
lettering either. Illustrations, backgrounds and mood only.

## Flows

A **flow** is a ComfyUI API graph whose inputs written as `"$key"` are
filled, in order, from the flow's own `params`, then the entry. The still
piece's `workflow` input picks the one still flow, the clip's picks
`wan22-i2v-14b`, its `wan22-i2v-14b-fast` draft or the non-commercial
`ltx-2.5` flow, and an edit always uses `qwen-image-edit`. The package ships
seven, derived from the official ComfyUI templates shipped with the pinned
ComfyUI's `comfyui_workflow_templates_json` 0.11.78 and Comfy-Org's native
SeedVR2 templates:

| Flow | Models | Capability | Pick it for |
|------|--------|------------|-------------|
| `z-image` | Z-Image base unet, Qwen3 clip, Z-Image VAE | `still` | photographic realism at full precision |
| `qwen-image-edit` | Qwen-Image-Edit-2511 unet (Apache-2.0), Qwen2.5-VL clip, Qwen-Image VAE | `edit` | editing a reference image by instruction |
| `wan22-i2v-14b` | Wan 2.2 I2V 14B high- and low-noise unets, UMT5 clip, Wan 2.1 VAE | `clip` | movement inside a still: fog, steam, a slow push in |
| `wan22-i2v-14b-fast` | the same, plus the high- and low-noise lightx2v LoRAs | `clip` | motion drafts in half the time |
| `ltx-2.5` | LTX-2.5 22B distilled unet, Gemma 4 12B clip, LTX video and audio VAEs (LTX-2.x Community, non-commercial above US$10M/yr) | `clip` | synchronized audio and multishot in one pass (24 to 32 GB VRAM) |
| `seedvr2` | SeedVR2 3B int8 unet (Apache-2.0), SeedVR2 EMA VAE | `restore` | diffusion restoration of degraded images (>= 18 GB VRAM) |
| `seedvr2-video` | SeedVR2 3B int8 unet (Apache-2.0), SeedVR2 EMA VAE | `restore-clip` | diffusion restoration of degraded videos (>= 18 GB VRAM) |

- `$prompt`, `$seed`, `$width`, `$height` and `$name` come from the entry;
  the edit and clip flows add `$image`, the uploaded reference or first frame,
  and the clip flow also takes `$length`.
- `$steps`, `$cfg`, `$sampler` (filled into `sampler_name`), `$scheduler`
  and `$shift` come from the flow's `params` unless the entry sets them.
  These are the defaults each flow ships, so a piece that sets none of them
  renders exactly as before:

  | Flow | steps | cfg | sampler | scheduler | shift |
  |------|-------|-----|---------|-----------|-------|
  | `z-image` | 25 | 4 | `res_multistep` | `simple` | 3 |
  | `qwen-image-edit` | 40 | 4 | `euler` | `simple` | 3.1 |
  | `wan22-i2v-14b` | 20 | 5 | `euler` | `simple` | 8 |
  | `wan22-i2v-14b-fast` | 4 | 1 | `euler` | `simple` | 8 |
  | `ltx-2.5` | 8 | 1 | `euler` | `simple` | 3 |
  | `seedvr2` | 1 | 1 | `euler` | `simple` | — |
  | `seedvr2-video` | 1 | 1 | `euler` | `simple` | — |

  Setting a knob the selected flow does not carry fails before anything is
  submitted, with the client's unknown-key error; the run never reaches the
  server. Wan also runs at 24 fps with Wan's own Chinese negative prompt as
  the default, and the rapido draft keeps the same size, length and fps and
  adds `lora_strength` 1.0 for its lightx2v LoRAs.
- The unet, clip, vae and LoRAs load by the filenames of the manifest
  models. The high-noise Wan unet samples the first half of the steps, the
  low-noise unet the second; overriding `steps` keeps that split.

The edit and clip flows list `uploads`: instead of a value they take a local
file. Before filling the graph, the runner posts the piece's `source` — or
each clip entry's first frame — to the server's `/upload/image` endpoint (the
lab's multipart protocol, `overwrite` set) and fills `$image` with the name
the server answers, `subfolder/name` when it names one. One upload serves
every edit entry; a clip uploads once per entry. The run prints
`<file> uploaded as <name>` — the file's name and the name the server stored
— so the log shows what reached the server.

At run start the runner links each facet model into the checkout where
ComfyUI looks — the unet into `models/diffusion_models/`, the clip into
`models/text_encoders/`, the vae into `models/vae/` and each lightx2v LoRA
into `models/loras/` — as symlinks, refreshed on every run. The link target
is the file `facet pull` downloaded under `models/direct`; nothing is copied.

## Your own flow

A still, an edit or a clip can run the piece's own flow file instead of a
package flow: `flow = "own-flow.json"` in `[inputs]`, a path to a JSON
file resolved relative to the piece. The file has the package shape —
`about`, `params` with the defaults, and `graph`, the ComfyUI API graph
whose inputs written as `"$key"` are filled from the params, then the
entry. An edit or clip flow lists `uploads`: without `"image"` there the
reference or the first frame never reaches the server, so a custom edit or
clip flow keeps `"uploads": ["image"]`. `flow` and `workflow` are mutually
exclusive: giving both fails before the server starts.

The starting point is a package flow: copy one from
`packages/comfy-xl/flows/` and change its knobs.
`examples/own-flow.toml` runs such a copy of `z-image` with steps raised
from 25 to 30. With `flow` the run behaves exactly as with a package flow —
the same entries, the same `$image` upload, the same downloads, the same
verify and preview — and the record's params carry the flow file's path
and its sha256.

Models stay facet's: every string input of the graph that names a model
file (any input whose name ends in `_name` on a loader node — `unet_name`,
`clip_name`, `vae_name`, `ckpt_name`, `lora_name`) must be one of the files
the manifest pins. Anything else fails before the server starts, with an
error naming the file and listing the allowed ones; that keeps facet's
license tracking true. A graph node class ComfyUI does not know fails with
ComfyUI's own error, surfaced in the runner error — facet installs no
custom nodes. VRAM is the author's responsibility: a 24 GB card runs the
package flows, and a custom flow that loads more or wider graphs is on the
author to fit.

## Assets

One run writes one PNG per entry, each with a record (`kind = "image"`,
`mime = "image/png"`, `seed` the entry's seed, `params` the values actually
used — the flow's defaults merged with the entry, so the sampling knobs and
the negative prompt the flow supplied show too — and `properties` carrying
`width`, `height` and `seed`). A clip run writes one
MP4 per entry instead, with `kind = "video"` and `mime = "video/mp4"`. A
`wan22-i2v-14b-fast` draft writes `<name>-borrador.mp4` and adds
`draft = true` to its properties; every other record keeps `width`,
`height` and `seed` alone. Every record also carries `license` — the
flow's unet row (or a capped row if a custom flow mixes one in): `model`,
`spdx`, `commercial_use`, and `terms_url` when set, so the Apache-2.0 or
LTX-2.x Community tier travels with each asset. The runner prints one `<name>.png ok` or
`<name>.mp4 ok` line per output, with no absolute path and no timing. An
edit or clip run uploads first, so its log starts with the
`<file> uploaded as <name>` lines and then the `<name>.png ok` or
`<name>.mp4 ok` lines.

## Verification and doctor

`verify` opens every PNG with Pillow and passes when its pixel size equals
the entry's `width` and `height`, reporting both as metrics and thresholds
(`verifier = "pillow"`). An edit with its reference still present is held
further: the output must keep the source's aspect (within 5 %) and score at
least 0.6 identity against it on 64x64 thumbnails, reported as
`aspect_error` and `identity` with `max_aspect_error` and `min_identity`
thresholds. A clip's MP4 is probed with the FFmpeg binary that
`imageio-ffmpeg` ships: `verify` reads its resolution and frame rate, counts
its frames and passes when they equal the entry's `width`, `height`, 24 fps
and `length` (`verifier = "ffmpeg"`). A wrong size, a wrong frame rate or an
unreadable file is a failed verdict, never a crash.

`facet preview <name>.png` writes `<name>.png.preview.json` (the `image`
schema) with the name, prompt, seed and measured width and height, and the
image viewer shows the picture itself, click to enlarge. A clip's preview is
the `video` schema: name, prompt, seed, the probed width, height, frame count
as `length`, and `fps`, shown in the video viewer.

`facet doctor comfy-xl` runs the package's checks:

- `gpu` (quick): `nvidia-smi -L` sees an NVIDIA GPU.
- `gpu_free` (quick): no other process holds GPU memory, unless the server
  facet started answers `/system_stats`.
- `models` (quick): the eighteen manifest models are present with their byte
  counts.
- `ltx_vram` (quick): 24 GB of VRAM is the LTX-2.5 minimum and 32 GB is
  comfortable; below 24 GB it fails and names `wan22-i2v-14b`.
- `licenses` (quick): the fourteen Apache-2.0 rows allow commercial use; the four
  LTX-2.5 rows do not (LTX-2.x Community, under US$10M/yr revenue), so the check
  fails and names that cap as its fix.
- `checkout` (quick): the pinned ComfyUI checkout exists with `main.py`.
- `server` (full): the started ComfyUI answers `/system_stats`.

Every pull-fixable failure names `facet pull comfy-xl` as its fix. The facet
readiness gate separately checks the GPU, VRAM, RAM and disk the manifest
declares, and the licence acceptance.

## Licences

The tool is ComfyUI (GPL-3.0-or-later); the runner's own dependencies are
Pillow (MIT-CMU) and imageio-ffmpeg (BSD-2-Clause, the FFmpeg binary `verify`
probes clips with). The fourteen Apache-2.0 manifest models — the Z-Image base unet, its
Qwen3 clip and VAE, the two Wan 2.2 I2V 14B unets (high and low noise), the
UMT5 clip, the Wan 2.1 VAE, the two lightx2v LoRAs, the Qwen-Image-Edit-2511
edit unet with its Qwen2.5-VL clip and VAE, and the SeedVR2 3B int8 unet
with its EMA VAE — are Apache-2.0, commercial use
allowed, and no acceptance is needed. The four LTX-2.5 models — the 22B
distilled unet, the Gemma 4 12B clip and the video and audio VAEs — are the
LTX-2.x Community License (`commercial_use` false, acceptance required): they
are non-commercial above US$10M/yr revenue and back the `ltx-2.5` flow only.
The manifest records each model's direct URL and sha256, measured from the
lab's clone.

## Machine cost

`requirements` in the manifest: **GPU**, **24 GB VRAM**, **32 GB RAM**,
**170 GB disk**, exclusive (the default) on Linux — one heavy job at a time.
The first `facet pull comfy-xl` clones ComfyUI, builds its venv and
downloads the models; later runs are offline. On an 8 GB card, use `comfy`.

## Bundled examples

`facet example <capability> --run` copies the capability's example, with
every file it names, into a fresh folder and runs it there:

- `comfy-xl.clip` — `examples/clip.toml`: `facet example comfy-xl.clip --run`
- `comfy-xl.edit` — `examples/edit.toml`: `facet example comfy-xl.edit --run`
- `comfy-xl.still` — `examples/own-flow.toml`: `facet example comfy-xl.still --run`

The first run pulls ComfyUI and its models; every flow needs a 24 GB card.
