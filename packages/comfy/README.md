# comfy

Stills, reference-guided edits and clips with ComfyUI: `facet run comfy.still
<piece.toml>` turns each `[[inputs.image]]` entry into `<name>.png` beside the
piece file, `facet run comfy.edit <piece.toml>` does the same from one
reference image, changing it by instruction, and `facet run comfy.clip
<piece.toml>` animates a still into `<name>.mp4`. All three belong to the
**`image`** facet; the first two write the **`image`** kind and show through
the image viewer, the clip writes the **`video`** kind and shows through the
video viewer. A GPU is required: one model at a time. Measured end to end on an
RTX 5060 8 GB (comfy 0.5.2, one run each, whole `facet run` including starting
ComfyUI and loading the models):

| Capability | Workflow | Size | Time |
|------------|----------|------|------|
| `comfy.still` | `flux2-klein-4b` | 1024 × 576 | 3 min 38 s |
| `comfy.still` | `flux3-klein` | 1344 × 768 | 3 min 26 s |
| `comfy.edit` | `flux2-klein-img2img` | 1344 × 768 | 4 min 24 s |
| `comfy.edit` | `flux3-klein-edit` | reference 1100 × 1100, output 1024 × 1024 | 233 s to 306 s per image (comfy 0.5.4, measured end to end): drawing 51 s to 69 s, the rest is model loading |
| `comfy.clip` | `wan22-i2v` | 960 × 576, 25 frames (smaller sizes generate at the 960 × 576 area and reduce) | 83 s to 109 s; 1280 × 704: 241 s to 258 s |
| `comfy.still` | `z-image-turbo` | | not measured yet |
| `comfy.clip` | `wan22-i2v-fast` | | not measured yet |

On 8 GB the first step takes 74 s to 96 s of model initialization and several images in one piece do not save time; see `references/server.md`.

**AMD Radeon on Linux.** On a native Linux machine with an AMD Radeon card and the amdgpu driver, the server installs PyTorch for ROCm 7.2 from its hashed `rocm.lock` instead of the NVIDIA build. The supported card for now is the RX 7900 XTX class with 24 GB. Windows and WSL are not supported, and this path has not been verified on a card yet. `rocm.lock` uses PyTorch 2.14.1 for ROCm 7.2 from pytorch.org; AMD does not test those wheels, and its official PyTorch for Radeon (gfx1100 included) is 2.9.1 for ROCm 7.2.1 from repo.radeon.com. `rocm-official.lock` pins AMD's wheels as a fallback; it is not used until a package's `[engine.server.amd] lock` points to it.

ComfyUI 0.48.0 runs as a facet-pinned checkout under an `[engine.server]`:
`facet pull comfy` clones the pinned
revision `96489a738aa2b10cf8505d63348543d5d9e0595a` into the facet home,
builds its venv from its `requirements.txt`, and downloads the thirteen
models next to it. For the duration of a verb facet starts
`main.py --listen 127.0.0.1 --port <free> --disable-pinned-memory`; the
runner reaches it through `FACET_SERVER_URL`. The flag is package-wide: the
Wan flow peaked at 18 of 19 GB of RAM without it, and it changes nothing for
the still flows. Nothing is installed globally.

## Piece format

The fields below are what `facet describe comfy.still --json` reports.

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `image` | array | yes | — | at least one entry; each writes one PNG |
| `image[].name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; the asset base name |
| `image[].prompt` | string | yes | — | English; illustration, backgrounds or mood only |
| `image[].seed` | integer | yes | — | same seed and prompt give the same image |
| `image[].width` | integer | no | `1344` | 64 to 2048, a multiple of 64 |
| `image[].height` | integer | no | `768` | 64 to 2048, a multiple of 64 |
| `image[].steps` | integer | no | flow default | sampling steps, at least 1; the flow's own is 8 on z-image-turbo, 16 on flux3-klein and 4 on flux2-klein-4b |
| `image[].cfg` | number | no | flow default | classifier-free guidance, at least 0; the flow's own is 1 |
| `image[].sampler` | string | no | flow default | sampler name; the flow's own is `res_multistep` on z-image-turbo and `euler` on the klein flows |
| `image[].scheduler` | string | no | flow default | scheduler name; the flow's own is `simple`, and the klein flows have none, so setting it there fails |
| `image[].shift` | number | no | flow default | model sampling shift, at least 0; the flow's own is 3, and the klein flows have none, so setting it there fails |
| `image[].bbox` | string | no | — | boxes on the 0-1000 grid for layout, folded into the prompt; flux2-klein-4b carries none, so setting it there fails |
| `workflow` | enum | no | `flux2-klein-4b` | `"flux2-klein-4b"`, `"z-image-turbo"` or `"flux3-klein"`; picks the still flow, omitting it uses the free `"flux2-klein-4b"` (Apache-2.0). `flux3-klein` needs the FLUX Kommunity licence accepted and a Hugging Face token to download |
| `flow` | path | no | — | own flow file beside the piece; exclusive with `workflow` |

```toml
[inputs]
image = [
  { name = "video-still", prompt = "Misty pine forest at dawn, soft volumetric light through the trees, muted teal and amber palette, large empty area of fog on the left", seed = 11 },
  { name = "watercolor", prompt = "Loose watercolor painting of a colonial street in a small Andean town, colorful facades with wooden balconies, cobblestones, green mountains", seed = 14, width = 1344, height = 768 },
]
```

An unknown key in an entry — or in the piece's `[inputs]` — fails piece
validation with `invalid_input`, as the lab's `tools/comfy.py` errors on an
unknown key.

## Edits

`comfy.edit` iterates an image instead of rerolling it: a first `source`
reference image for the whole piece, at the `[inputs]` level, with up to
nine more in `images` beside it, then one instruction per entry. Each
`[[inputs.image]]` entry carries its own `name`, `seed`, `width`, `height`
and `prompt`, and never an `image` key — piece validation refuses one
there. A clip is the opposite: it takes no `source`, and `image` sits
inside each entry as that clip's first frame. The lab's verdict on the
edit flows holds here: **guided by reference images, no denoise slider.**
It is reference-guided, not strength-guided. Editing keeps the framing
and the character and changes what the instruction says: a linocut
restyle, another palette, a different mood. Trying amounts of change is
not what this capability is for; if a gradual transformation needs a
strength knob, that is a separate flow.

The fields below are what `facet describe comfy.edit --json` reports.

Omitting `width` and `height` keeps the source's aspect at the flow's
pixel count; a pair more than 5 % off it is refused, so crop the source
first for another framing.

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `source` | path | yes | — | first reference image, relative to the piece; missing fails `invalid_input` |
| `images` | array | no | — | up to nine more reference images beside `source` |
| `workflow` | enum | no | `flux2-klein-img2img` | `flux2-klein-img2img` (Apache-2.0, uncapped commercial use, no denoise control, the default) or `flux3-klein-edit` (strongest edits, FLUX Kommunity licence) |
| `image` | array | yes | — | at least one entry; each writes one PNG |
| `image[].name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; the asset base name |
| `image[].prompt` | string | yes | — | English instruction describing the edit |
| `image[].seed` | integer | yes | — | same seed, prompt and reference give the same image |
| `image[].width` | integer | no | source aspect | 64 to 2048, a multiple of 64 |
| `image[].height` | integer | no | source aspect | 64 to 2048, a multiple of 64 |
| `image[].steps` | integer | no | flow default | sampling steps, at least 1; the flow's own is 16 |
| `image[].bbox` | string | no | — | boxes on the 0-1000 grid for layout, folded into the prompt |

| `image[].cfg` | number | no | flow default | classifier-free guidance, at least 0; the flow's own is 1 |
| `image[].sampler` | string | no | flow default | sampler name; the flow's own is `euler` |

The entries take the same name, prompt, seed, width and height as `still`,
plus the edit flow's steps, cfg, sampler and bbox — not the scheduler or
shift, which the klein flows do not carry — so `verify` and `preview` work
unchanged. `workflow` picks the edit flow: `flux2-klein-img2img` by default,
the free one, whose models are Apache-2.0 with uncapped commercial use;
`flux3-klein-edit` is the licence-gated option and needs the FLUX Kommunity
licence accepted.
The edit also takes `flow`, an own flow file beside the piece, exclusive
with `workflow`. The references upload once per run and guide every entry.

```toml
[inputs]
source = "flux2-klein-4b/editorial-illustration.png"

[[inputs.image]]
name = "print-iteration"
seed = 242
width = 1344
height = 768
prompt = "Edit the reference image into a two-color linocut print in deep indigo and warm cream. Preserve the woman reading under the desk lamp, the framing, and the large geometric shapes. Use rough carved edges and visible paper grain. Do not add lettering or symbols."
```

That pair is the approved piece (`examples/img2img.toml`):
`print-iteration.png` came from `editorial-illustration.png` at 1344 × 768, keeping the character and framing while turning the picture into
a blue and cream print.

A clip instead carries `image` per entry — the clip's first frame — and no
`source`:

```toml
[inputs]
workflow = "wan22-i2v"

[[inputs.image]]
name = "pine-fog"
image = "video-still.png"
seed = 51
prompt = "Fog drifting slowly between the pine trees at dawn, soft light rays shifting through the mist, calm and quiet"
```


## Clips

`comfy.clip` animates a still: each entry carries its own `image`, the clip's
first frame, and a prompt in English that describes what moves. It writes an
MP4, the `video` kind, and is the one capability here for motion **inside**
the frame.

**Draft first.** A camera move over a still — a zoom, a pan, a slow push from
a flat image — belongs to HyperFrames with GSAP: seconds instead of minutes,
and reproducible frame by frame. Reach for Wan only when something inside
the picture has to move: fog advancing, steam rising, water rippling, light
drifting. Even then the motion guidance is narrow: steam and fog read clearly
in a two-second clip, while a subtle camera move, even one the prompt names,
barely registers. Do not spend minutes on a move GSAP draws in one second: a
measured 25-frame wan22-i2v clip took 83 s to 109 s at 960 × 576 and 241 s to
258 s at 1280 × 704. Smaller sizes generate at the 960 × 576 area and reduce
to the size asked, so they stay clean.

The fields below are what `facet describe comfy.clip --json` reports.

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

| `image[].steps` | integer | no | flow default | sampling steps, at least 1; the flow's own is 20 on wan22-i2v and 4 on wan22-i2v-fast |
| `image[].cfg` | number | no | flow default | classifier-free guidance, at least 0; the flow's own is 5 on wan22-i2v and 1 on wan22-i2v-fast |
| `image[].sampler` | string | no | flow default | sampler name; the flow's own is `uni_pc` on wan22-i2v and `euler` on wan22-i2v-fast |
| `image[].scheduler` | string | no | flow default | scheduler name; the flow's own is `simple` |
| `image[].shift` | number | no | flow default | model sampling shift, at least 0; the flow's own is 8 |
| `image[].negative` | string | no | flow default | what to keep out of the clip; omitting it keeps Wan's official Chinese negative, and `wan22-i2v-fast` at cfg 1 ignores it |
| `workflow` | enum | no | — | `"wan22-i2v"`, or `"wan22-i2v-fast"` for a draft-only clip; omitting it uses `"wan22-i2v"` |
| `flow` | path | no | — | own flow file beside the piece; exclusive with `workflow` |

The length must be `4n+1` frames — 49, 121 — because the Wan latent keeps one
frame plus groups of four. The schema cannot express that, so piece validation
accepts any integer; an off-form length reaches ComfyUI and fails the run as
`runner_failed`. The clip is 1280 × 704 at 24 fps.

```toml
[inputs]
workflow = "wan22-i2v"
image = [
  { name = "pine-fog", image = "video-still.png", seed = 51, prompt = "Fog drifting slowly between the pine trees at dawn, soft light rays shifting through the mist, very slow camera push in, calm and quiet, cinematic" },
]
```

Each entry's first frame is uploaded on its own: the runner posts it to
`/upload/image` (the same multipart protocol as an edit) and fills `$image`
with the name the server answers, so one piece can animate several different
stills. The log prints one `<file> uploaded as <name>` line per entry.

Three approved clips (`examples/clips.toml`), two seconds each at 1280 × 704
(timing at this size not measured yet): `pine-fog.mp4` (fog
drifting between pine trees), `cup-steam.mp4` (steam rising from a ceramic
cup, static camera) and `street-watercolor.mp4` (a slow pan along a watercolor
street). The forest and the cup are the reliable pair: something visible
inside the frame moves.

### Drafts

`workflow = "wan22-i2v-fast"` runs the same Wan graph with FastWan's
`Wan2_2_5B_FastWanFullAttn_lora_rank_128_bf16.safetensors` LoRA, four steps
and a CFG of 1, so a clip takes about half the time. It is a **draft**:
halfway through it drifts from the input image — the light and the
composition change — so it is for trying a movement, never a final render or
a piece of an assembly. The runner names every draft output
`<name>-borrador.mp4` and its record carries `properties.draft = true`, so
no draft passes for a final. The approved draft sample is
`examples/pine-fog-fast.mp4`.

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
piece's `workflow` input picks one of the three still flows, the clip's picks
`wan22-i2v` or its `wan22-i2v-fast` draft, and the edit's picks
`flux2-klein-img2img` (the default) or `flux3-klein-edit`. The package ships seven, copied from the lab's
`tools/comfy/` — all unchanged except the edit flows, whose params open to
1344 × 768 (the lab's default 1024 × 1024):

| Flow | Models | Capability | Pick it for |
|------|--------|------------|-------------|
| `z-image-turbo` | Z-Image Turbo unet, the shared Qwen clip, the Z-Image VAE | `still` | photographic realism |
| `flux3-klein` | FLUX 3 Image Klein unet, the Qwen3-VL 4B clip, the FLUX.2 VAE | `still` | composed scenes |
| `flux2-klein-4b` | FLUX.2 klein 4B unet, the shared Qwen clip, the FLUX.2 VAE | `still` | uncapped commercial use |
| `flux3-klein-edit` | FLUX 3 Image Klein unet, the Qwen3-VL 4B clip, the FLUX.2 VAE | `edit` | editing by instruction from up to ten references |
| `flux2-klein-img2img` | FLUX.2 klein 4B unet, the shared Qwen clip, the FLUX.2 VAE | `edit` | free edit under Apache-2.0 from one reference, uncapped commercial use |
| `wan22-i2v` | Wan 2.2 TI2V 5B unet, the UMT5 clip, the Wan 2.2 VAE | `clip` | movement inside a still: fog, steam, a slow push in |
| `wan22-i2v-fast` | Wan 2.2 TI2V 5B unet, the UMT5 clip, the Wan 2.2 VAE, the FastWan LoRA | `clip` | motion drafts in half the time |

- `$prompt`, `$seed`, `$width`, `$height` and `$name` come from the entry;
  the edit and clip flows add `$image`, the uploaded reference or first frame
  (`flux3-klein-edit` adds `$image2` to `$image10` for the `images` references
  and `$bbox` for layout boxes, both also on `flux3-klein`),
  and the clip flow also takes `$length`.
- `$steps`, `$cfg`, `$sampler` (filled into `sampler_name`), `$scheduler`
  and `$shift` come from the flow's `params` unless the entry sets them.
  These are the defaults each flow ships, so a piece that sets none of them
  renders exactly as before:

  | Flow | steps | cfg | sampler | scheduler | shift |
  |------|-------|-----|---------|-----------|-------|
  | `z-image-turbo` | 8 | 1 | `res_multistep` | `simple` | 3 |
  | `flux3-klein` | 16 | 1 | `euler` | — | — |
  | `flux2-klein-4b` | 4 | 1 | `euler` | — | — |
  | `flux3-klein-edit` | 16 | 1 | `euler` | — | — |
  | `flux2-klein-img2img` | 4 | 1 | `euler` | — | — |
  | `wan22-i2v` | 20 | 5 | `uni_pc` | `simple` | 8 |
  | `wan22-i2v-fast` | 4 | 1 | `euler` | `simple` | 8 |

  Setting a knob the selected flow does not carry — `scheduler` or `shift`
  on a klein flow, `bbox` on the FLUX.2 flows — fails before anything is
  submitted, with the client's unknown-key error; the run never reaches the
  server. Wan's params are also width 1280, height 704, length 49 and 24 fps,
  with Wan's own Chinese negative prompt as the default. The rapido draft
  keeps the same size, length and fps and adds `lora_strength` 1.0 for its
  FastWan LoRA.
- The unet, clip, vae and LoRA load by the filenames of the manifest models;
  the z-image-turbo and FLUX.2 flows share the one Qwen clip file, the two
  FLUX 3 flows load the Qwen3-VL 4B clip, while both Wan flows load the one
  UMT5 clip and VAE and the rapido draft adds the FastWan LoRA.

The edit and clip flows list `uploads`: instead of a value they take a local
file. Before filling the graph, the runner posts the piece's `source` — or
each clip entry's first frame — to the server's `/upload/image` endpoint (the
lab's multipart protocol, `overwrite` set) and fills `$image` with the name
the server answers, `subfolder/name` when it names one. On
`flux3-klein-edit` the piece's `images` upload as `image2` onward, and an empty
slot is left out of the graph (the older edit flows repeat `image` into it). One upload set serves every edit entry; a clip uploads
once per entry. The run prints `<file> uploaded as <name>` — the file's
name and the name the server stored — so the log shows what reached the
server.

At run start the runner links each facet model into the checkout where
ComfyUI looks — the unet into `models/diffusion_models/`, the clip into
`models/text_encoders/`, the vae into `models/vae/` and the FastWan LoRA into
`models/loras/` — as symlinks, refreshed on every run. The link target is
the file `facet pull` downloaded under `models/direct`; nothing is copied.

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

An own flow is gated by the models it loads, not by its capability. A copy
of `flux2-klein-img2img.json` loads only Apache-2.0 models and needs no
acceptance; a copy of `flux3-klein-edit.json` loads FLUX Kommunity models
and needs that licence accepted. The package never accepts a licence on
anyone's behalf.

The starting point is a package flow: copy one from `packages/comfy/flows/`
and change its knobs. `examples/own-flow.toml` runs such a copy of
`z-image-turbo` with steps raised from 8 to 10. With `flow` the run behaves
exactly as with a package flow — the same entries, the same `$image`
upload, the same downloads, the same verify and preview — and the record's
params carry the flow file's path and its sha256.

Models stay facet's: every string input of the graph that names a model
file (any input whose name ends in `_name` on a loader node — `unet_name`,
`clip_name`, `vae_name`, `ckpt_name`, `lora_name`) must be one of the files
the manifest pins. Anything else fails before the server starts, with an
error naming the file and listing the allowed ones; that keeps facet's
license tracking true. A graph node class ComfyUI does not know fails with
ComfyUI's own error, surfaced in the runner error — facet installs no
custom nodes. VRAM is the author's responsibility: an 8 GB card runs the
package flows, and a custom flow that loads more or wider graphs is on the
author to fit.

## Assets

One run writes one PNG per entry, each with a record (`kind = "image"`,
`mime = "image/png"`, `seed` the entry's seed, `params` the values actually
used — the flow's defaults merged with the entry, so the sampling knobs and
the negative prompt the flow supplied show too — and `properties` carrying
`width`, `height` and `seed`). A clip run writes one
MP4 per entry instead, with `kind = "video"` and `mime = "video/mp4"`. A
`wan22-i2v-fast` draft writes `<name>-borrador.mp4` and adds `draft = true`
to its properties; every other record keeps `width`, `height` and `seed`
alone. The runner prints one `<name>.png ok` or `<name>.mp4 ok` line per
output, with no absolute path and no timing. An edit or clip run uploads
first, so its log starts with the `<file> uploaded as <name>` lines and then
the `<name>.png ok` or `<name>.mp4 ok` lines.

## Verification and doctor

`verify` opens every PNG with Pillow and passes when its pixel size equals
the entry's `width` and `height`, reporting both as metrics and thresholds
(`verifier = "pillow"`). A clip's MP4 is probed with the FFmpeg binary that
`imageio-ffmpeg` ships: `verify` reads its resolution and frame rate, counts
its frames and passes when they equal the entry's `width`, `height`, 24 fps
and `length` (`verifier = "ffmpeg"`). A wrong size, a wrong frame rate or an
unreadable file is a failed verdict, never a crash.

`facet preview <name>.png` writes `<name>.png.preview.json` (the `image`
schema) with the name, prompt, seed and measured width and height, and the
image viewer shows the picture itself, click to enlarge. A clip's preview is
the `video` schema: name, prompt, seed, the probed width, height, frame count
as `length`, and `fps`, shown in the video viewer.

`facet doctor comfy` runs the package's checks:

- `gpu` (quick): `nvidia-smi -L` sees an NVIDIA GPU.
- `gpu_free` (quick): no other process holds GPU memory, unless the server
  facet started answers `/system_stats`.
- `models` (quick): the thirteen manifest models are present with their byte
  counts.
- `licenses` (quick): no model with `commercial_use` false is mistaken for
  an uncapped one; the FLUX Kommunity rows fail closed with the US$5M/yr
  cap as their fix.
- `checkout` (quick): the pinned ComfyUI checkout exists with `main.py`.
- `server` (full): the started ComfyUI answers `/system_stats`.

Every pull-fixable failure names `facet pull comfy` as its fix. The facet
readiness gate separately checks the GPU, RAM and disk the manifest
declares, and the licence acceptance.

## Hugging Face token and the wait

The free flows (`flux2-klein-4b`, `flux2-klein-img2img`, `z-image-turbo` and the
Wan clips) need no token. The FLUX 3 flows (`flux3-klein`, `flux3-klein-edit`)
are gated: accept the licence on their Hugging Face page, then store your own
read-only token as the `huggingface-token` secret (`https://huggingface.co/settings/tokens`).
The runner never reads or prints it; facet core sends it only to huggingface.co.
Without a stored token a FLUX 3 pull fails with the refusal core explains.

The wait for a ComfyUI job is at least 900 s and grows with the work asked:
`60 + 2 × frames × steps × (width × height) / (1280 × 704)` seconds, frames being
`length` for clips and 1 for stills and edits. A 1280 × 704, 49-frame, 20-step
clip waits 2020 s. Above 10800 s the request is refused before anything is sent,
so ask for fewer frames or steps, or a smaller size.

## Version 0.5.3

`flux3-klein` now samples as BFL's official workflow does: a ModelSamplingFlux (shifts 2.77259) feeds one KSampler on the simple scheduler, with an empty CLIPTextEncode as the negative, replacing the FLUX 2 sampling path. `flux3-klein-edit` gathers its source and up to nine extra references in one ReferenceMultiLatent at 1 MP instead of a VAEEncode and ReferenceLatent chain, and an unfilled reference slot is left out of the graph.

## Version 0.5.2

The FLUX 3 flows (`flux3-klein`, `flux3-klein-edit`) load their own text encoder,
Qwen3-VL 4B (`qwen3vl_4b_fp8_scaled.safetensors`), with CLIPLoader type `flux3`,
instead of the FLUX 2 Qwen 3 4B file with type `flux2`; the old pairing failed
with "mat1 and mat2 shapes cannot be multiplied". The new manifest model
`flux3-qwen3vl-clip` (about 5.2 GB) is placed in `models/text_encoders/`. The
FLUX 2 flows are unchanged.

## Version 0.5.1

The pinned ComfyUI moves from v0.39.2 to v0.48.0 (`96489a738aa2b10cf8505d63348543d5d9e0595a`).
v0.39.2 has no `Flux3` model class, so `flux3-klein-edit` failed with "Could not
detect model type" while `facet doctor comfy` passed. The new `comfy-classes.toml`
maps each diffusion model to the ComfyUI class that detects it, and the
`comfy-classes` CI job fails when a mapped class is missing from the pinned
`comfy/supported_models.py`. `requires_facet` stays `>=0.1.0b7,<0.2`.

## Version 0.5.0

Pieces that name no `workflow` now run the free flows: a still uses
`flux2-klein-4b` (was `flux3-klein`) and an edit uses `flux2-klein-img2img`
(was `flux3-klein-edit`). Pieces that name a workflow are unchanged; name
`flux3-klein` or `flux3-klein-edit` to keep the FLUX 3 flows, which still
need the FLUX Kommunity licence. The optional `huggingface-token` secret and
the size-aware ComfyUI wait are new; `requires_facet` stays `>=0.1.0b7,<0.2`.

## Licences

The tool is ComfyUI (GPL-3.0-or-later); the runner's own dependencies are
Pillow (MIT-CMU) and imageio-ffmpeg (BSD-2-Clause, the FFmpeg binary `verify`
probes clips with). Eleven of the thirteen manifest models — the Z-Image Turbo
unet, the FLUX.2 klein 4B unet, the Wan 2.2 TI2V 5B unet, their three VAEs, the
Qwen clip the Z-Image and FLUX.2 flows share (one file, listed for both), the
Qwen3-VL 4B clip the FLUX 3 flows load, the UMT5 clip Wan loads and the FastWan
LoRA — are Apache-2.0, commercial use allowed, and no acceptance is needed. The other two — the FLUX 3 Image
Klein unet and its VAE — are FLUX-Kommunity-NC: non-commercial, with
commercial output generation only for qualifying users under US$5M/yr
revenue, and acceptance required. Every receipt carries its flow's
`license`, so the tier travels with the asset.
The manifest records each model's direct URL and sha256, measured from the
lab's clone.

## Machine cost

`requirements` in the manifest: **GPU**, **16 GB RAM**, **48 GB disk**,
exclusive (the default) on Linux — one heavy job at a time. The first `facet
pull comfy` clones ComfyUI, builds its venv and downloads about 45.4 GB of models (the shared Qwen clip
downloads once); later runs are offline. A still
or an edit fits the 8 GB reference GPU with room to spare; a clip fills it,
about 7.8 GB of VRAM and 6.5 GB of RAM, so nothing else may hold the GPU.

## Bundled examples

`facet example <capability> --run` copies the capability's example, with
every file it names, into a fresh folder and runs it there:

- `comfy.clip` — `examples/clips.toml`: `facet example comfy.clip --run`
- `comfy.edit` — `examples/img2img.toml`: `facet example comfy.edit --run`
- `comfy.still` — `examples/own-flow.toml`, `examples/z-image-turbo/stills.toml`: `facet example comfy.still --run`

The first run pulls ComfyUI and its models; the flows need a GPU.
