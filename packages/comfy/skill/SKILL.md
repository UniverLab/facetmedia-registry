---
name: comfy
description: Stills, reference-guided edits and short clips with ComfyUI, checked by pixel size and video probe.
---
# ComfyUI

Turn prompts into still illustrations with the lab's ComfyUI flows, iterate
one by instruction from a reference image, and animate a still into a short
clip. The capabilities write the `image` and `video` kinds and are checked by
pixel size and by probing the MP4.

**AMD Radeon on Linux.** On a native Linux machine with an AMD Radeon card and the amdgpu driver, the server installs PyTorch for ROCm 7.2 from its hashed `rocm.lock` instead of the NVIDIA build. The supported card for now is the RX 7900 XTX class with 24 GB. Windows and WSL are not supported, and this path has not been verified on a card yet.

## When to use

- `comfy.still` for illustration, backgrounds or mood: a scene, an object,
  an editorial drawing, a watercolor. Pick the flow with the piece's
  `workflow` input: `flux2-klein-4b` (the default: free, uncapped commercial
  use under Apache-2.0) 3 min 38 s at 1024 × 576 on an RTX 5060 8 GB
  (measured end to end, comfy 0.5.2, one run); `z-image-turbo` for
  photographic realism, not measured yet; `flux3-klein` for composed scenes,
  3 min 26 s at 1344 × 768 on the same card, gated: it needs the FLUX
  Kommunity licence and a stored Hugging Face token to download.
- `comfy.edit` to change an image you already have while keeping its framing
  and character: another style, palette or mood. Its `workflow` picks
  `flux2-klein-img2img` (the default: free, Apache-2.0 throughout, uncapped
  commercial use, one reference, no denoise control) or `flux3-klein-edit`
  (strongest edits, FLUX Kommunity licence, up to ten reference images).
  No denoise slider either way — reference-guided, not strength-guided.
  `flux2-klein-img2img` takes 4 min 24 s at 1344 × 768 on an RTX 5060 8 GB
  (measured end to end, comfy 0.5.2, one run). `flux3-klein-edit` at 1024 × 1024
  with a 1100 × 1100 reference takes 233 s to 306 s end to end on an RTX 5060
  8 GB (comfy 0.5.4, measured end to end): the drawing of its 16 steps is
  51 s to 69 s, its first step 74 s to 96 s of model initialization. Several
  images in one piece do not save time. Edits shift flat background colours
  slightly: on a (236, 230, 215) background the VAE round trip alone gave
  (238, 231, 217) and the edit (238, 234, 224) to (239, 235, 226), so most of
  the blue shift comes from the model; when exact colours matter, correct them
  in a later step (the video-ops and imagemagick-style steps of the piece).
- `comfy.clip` to animate what is inside a still — fog advancing, steam
  rising, water rippling. `wan22-i2v` is movement-only: the prompt describes
  what moves inside the frame, never a camera move over a flat image. A
  25-frame clip on an RTX 5060 8 GB (measured end to end) took 83 s to 109 s
  at 960 × 576 and 241 s to 258 s at 1280 × 704. Smaller sizes generate at
  the 960 × 576 area and reduce to the size asked, so they stay clean.
  `wan22-i2v-fast` is the draft variant, not measured yet, and it drifts.
- A camera move over a still — a zoom, a pan, a slow push — belongs to
  HyperFrames with GSAP first: seconds instead of minutes, reproducible
  frame by frame. Reach for Wan only when something inside the picture has
  to move. Even then a subtle camera move, even one the prompt names, barely
  registers; do not spend minutes on a move GSAP draws in one second (the
  measured 25-frame wan22-i2v clip above took 83 s to 109 s at 960 × 576).
- Never for anything a person must read. Text, numbers, labels, charts and
  logos belong in HTML or SVG; a generated image carries image content only.

## Pieces

One entry per image, each with its own seed and size:

```toml
[inputs]
image = [
  { name = "video-still", prompt = "Misty pine forest at dawn, soft volumetric light through the trees, muted teal and amber palette, large empty area of fog on the left", seed = 11 },
]
```

For a still, `width` defaults to 1344 and `height` to 768, each between 64 and
2048 and a multiple of 64; for `comfy.edit` and `comfy.clip`, omitting
`width`/`height` follows the source's aspect at the flow's pixel count, and a
pair more than 5 % off it is refused — crop the source first for another framing.
`workflow` picks the still flow (`"flux2-klein-4b"`, `"z-image-turbo"` or
`"flux3-klein"`, omitting it uses the free `"flux2-klein-4b"`) or the clip flow
(`"wan22-i2v"` or `"wan22-i2v-fast"`, omitting it uses `"wan22-i2v"`); an
edit's `workflow` picks `"flux2-klein-img2img"` (the default, Apache-2.0
only, uncapped commercial use) or `"flux3-klein-edit"` (FLUX Kommunity
licence). Any of the three takes `flow` instead:
a path to the piece's own flow file, exclusive with `workflow`. An entry
may also set `steps`, `cfg`, `sampler`, `scheduler` and `shift`; each
defaults to the flow's own value — the Flows section lists every flow's
defaults — so a piece that sets none renders exactly as before. A still or
edit entry may also set `bbox`: boxes on the 0–1000 grid naming what goes
where, folded into the prompt for layout (the klein flows carry no
scheduler and no shift, so setting either there fails). Each entry
writes `<name>.png` — or `<name>.mp4` for a clip — beside the piece file,
so `--out build/` keeps generated assets away from sources.

The prompt is English and carries the manifest's guard: a whole word from
this list fails piece validation with `invalid_input` — caption, captions,
chart, graph, label, labels, letter, letters, logo, sign, text, title, word,
words. A refused word is refused even negated ("no text") and inside a
phrase ("folded letter"): the pattern scans the words, not the intent.
Digits are fine ("85mm lens"). The no-data rule holds for a still prompt, an
edit instruction and a clip's motion prompt alike: a generated frame carries
no lettering either.

### Edits

`comfy.edit` takes its first reference image, `source`, at the `[inputs]`
level — one for the whole piece, not one per entry — plus up to nine more
in `images` beside it. Each `[[inputs.image]]` entry carries its own `name`,
`seed`, `width`, `height` and `prompt`, and never an `image` key (piece
validation refuses one); an entry may add `bbox`, boxes on the 0–1000 grid
folded into the prompt:

```toml
[inputs]
source = "editorial-illustration.png"

[[inputs.image]]
name = "linocut"
seed = 242
width = 1344
height = 768
prompt = "Edit the reference image into a two-color linocut print in deep indigo and warm cream, preserving the framing and the large geometric shapes"
```

A clip is the mirror image: it takes no `source`, and `image` goes inside
each entry as that clip's first frame — `[[inputs.image]]` with
`image = "video-still.png"` beside its `prompt`, `seed`, `width` and
`height`. The engraved-plate recipe below is a full clip example.

## Prompting

Word order changes the picture: the model weighs the start of the prompt most,
so lead with what matters. The order that works across these flows is
**subject → action or style → context → lighting → camera**. Lighting carries
the most quality weight; name one light and one lens instead of piling on
style words.

`z-image-turbo` runs 8 steps at CFG 1: with guidance that low the negative
side is switched off, and the flow exposes no negative input at all, so an
"avoid X" clause buys nothing. Say what should be there instead — "sharp
focus", "neutral backdrop", "window light from the side", "natural skin
texture, visible pores", "85mm lens, shallow depth of field". Lock the seed
and change exactly one dial per run (steps, CFG or one prompt clause) to learn
what the prompt is doing; run three seeds and keep the best.

The klein flows expose no negative knob either, which matches the
model vendor's guidance that FLUX takes no negative prompt: describe the image
you want. facet's no-lettering rule is a deliberate product divergence, not a
model limit — the frames carry no type, so public FLUX advice about quoted
brand words and hex colours does not apply here. FLUX 3 Image Klein is
trained on full scene captions: write one complete caption per prompt, and
for edits add boxes on the 0–1000 grid (`bbox`) only when placement needs
them. A short prompt sent as typed gives a generic output.

For an edit, write the instruction in three parts — **target, change,
preservation** — in one sentence or three: "Replace the jacket's colour with
deep indigo. Preserve its cut, folds, lighting and position. Keep the face,
background and camera framing unchanged." One operation per run: a second
change applied on top of the first compounds drift. If unrelated detail moves,
restart from the original reference, never from the damaged output.

For a clip, describe motion, not content: **subject → motion → camera →
scene**. Name the movement with concrete verbs, one scene per clip, and only
what is visible in the first frame — the image already decides what appears.
Keep "static, still image, frozen, motionless, no movement" in a custom
negative (see the engraved-plate recipe). On `wan22-i2v-fast`, CFG 1 makes the
negative inert, so a fast draft tells you nothing about prompt-following.

`references/prompting.md` has the full skeletons and cue lists.

## Flows

A **flow** is a ComfyUI API graph whose inputs written as `"$key"` are
filled, in order, from the flow's own `params`, then the entry — the
registry's form of the lab's `"$clave"`. The package ships seven, copied
from the lab's `tools/comfy/` — all unchanged except the edit flows, whose
params open to 1344 × 768 (the lab's default 1024 × 1024);
`references/flows.md` documents
each graph's placeholders, params and uploads.

| Flow | Capability | Pick it for |
|------|------------|-------------|
| `z-image-turbo` | `still` | photographic realism, not measured yet |
| `flux3-klein` | `still` | composed scenes, 3 min 26 s at 1344 × 768 (RTX 5060 8 GB, comfy 0.5.2, one run, end to end) |
| `flux2-klein-4b` | `still` | uncapped commercial use, 3 min 38 s at 1024 × 576 (RTX 5060 8 GB, comfy 0.5.2, one run, end to end) |
| `flux3-klein-edit` | `edit` | editing by instruction from up to ten references, 233 s to 306 s at 1024 × 1024 with a 1100 × 1100 reference (RTX 5060 8 GB, comfy 0.5.4, measured end to end) |
| `flux2-klein-img2img` | `edit` | free edit under Apache-2.0 from one reference, uncapped commercial use, 4 min 24 s at 1344 × 768 (RTX 5060 8 GB, comfy 0.5.2, one run, end to end) |
| `wan22-i2v` | `clip` | movement inside a still: fog, steam, 83 s to 109 s at 960 × 576 and 241 s to 258 s at 1280 × 704, 25 frames (RTX 5060 8 GB, measured end to end); smaller sizes generate at the 960 × 576 area and reduce |
| `wan22-i2v-fast` | `clip` | motion drafts, not measured yet |

Each flow's sampling knobs and their defaults. An entry may set any of them
and wins over the flow; omitting one keeps this value, so a piece that sets
none renders exactly as before. Every flow takes `steps`, `cfg` and
`sampler`; a `—` is a knob that flow does not carry, and setting it there
fails with the client's unknown-key error before the server starts:

| Flow | `steps` | `cfg` | `sampler` | `scheduler` | `shift` |
|------|---------|-------|-----------|-------------|---------|
| `z-image-turbo` | 8 | 1 | `res_multistep` | `simple` | 3 |
| `flux3-klein` | 16 | 1 | `euler` | — | — |
| `flux2-klein-4b` | 4 | 1 | `euler` | — | — |
| `flux3-klein-edit` | 16 | 1 | `euler` | — | — |
| `flux2-klein-img2img` | 4 | 1 | `euler` | — | — |
| `wan22-i2v` | 20 | 5 | `uni_pc` | `simple` | 8 |
| `wan22-i2v-fast` | 4 | 1 | `euler` | `simple` | 8 |

For clips, `length` is frames at 24 fps and must be `4n+1` — 49 ≈ 2 s,
121 ≈ 5 s — because the Wan latent keeps one frame plus groups of four. A
clip is 1280 × 704 at 24 fps and fills the GPU: about 7.8 GB of VRAM and
6.5 GB of RAM, with nothing else on the card. The machine needs 16 GB of
RAM and 48 GB of disk for the pull.

facet treats ComfyUI as an `[engine.server]`: `facet pull comfy` clones the
pinned revision `96489a738aa2b10cf8505d63348543d5d9e0595a`, builds its venv
from `requirements.txt` and downloads the thirteen models; for the duration of a
verb facet starts

```
python main.py --listen 127.0.0.1 --port <port> --disable-pinned-memory
```

and the runner reaches it through `FACET_SERVER_URL`. `--disable-pinned-memory`
is package-wide, not per-flow: the Wan flow peaked at 18 of 19 GB of RAM
without it, and it changes nothing for the still flows.
`references/server.md` has the full launch and health details;
`references/seeds.md` the seed behavior.

## Your own flow

A still, an edit or a clip can run the piece's own flow file instead of a
package flow: `flow = "own-flow.json"` in `[inputs]`, resolved relative
to the piece. The file has the package shape — `about`, `params` with the
defaults, and `graph` with `"$key"` placeholders — and an edit or clip flow
keeps `"uploads": ["image"]`, or the reference never reaches the server.
Copy a package flow from `packages/comfy/flows/`; `examples/own-flow.toml`
runs such a copy of `z-image-turbo` with steps 10. `flow` and `workflow`
together fail before the server starts. An own flow is gated by the models
it loads, not by its capability: a copy of `flux2-klein-img2img.json` needs
no acceptance, a copy of `flux3-klein-edit.json` needs the FLUX Kommunity
licence accepted. No licence is ever accepted on anyone's behalf. Every model file the graph names
(any `*_name` loader input) must be one of the manifest's pinned files, or
the run fails naming it and listing the allowed ones. Unknown node classes
fail with ComfyUI's own error; facet installs no custom nodes. VRAM is the
author's: an 8 GB card runs the package flows.

When you author an edit graph, derive the sampler's latent from the scaled
source rather than from an empty latent at another size: an edit inherits its
geometry from the reference, and a mismatched empty latent silently
resynthesises a plastic-looking image instead of failing. Validate node
schemas with `/object_info`, match IMAGE (`[B,H,W,C]` float) against MASK
(`[B,H,W]`) across every link, and keep a save or preview sink on the terminal
node.

## Drafts

`workflow = "wan22-i2v-fast"` runs the same Wan graph with FastWan's
`Wan2_2_5B_FastWanFullAttn_lora_rank_128_bf16.safetensors` LoRA, four steps
and a CFG of 1, so a clip takes about half the time. It is a **draft**:
halfway through it drifts from the input image — the light and the
composition change — so it is for trying a movement, never a final render or
a piece of an assembly. The runner names every draft output
`<name>-borrador.mp4` and its record carries `properties.draft = true`, so
no draft passes for a final. Wan2.2-TI2V-5B-Turbo was rejected (no declared
licence) and LTX-2 was rejected (own licence, quantized-only at 8 GB); the
lab's approved draft sample is `examples/pine-fog-fast.mp4`.

## Animating an engraved plate

The lab's winning recipe for animating an engraved plate — a still that must
stay a 19th-century copperplate engraving while something mechanical moves
inside it — runs on the full `wan22-i2v` flow, never rapido: at cfg 1 rapido
ignores the negative and drifts halfway through. Describe the motion first,
explicitly and constant through the whole clip ("spins clockwise
continuously", "up and down again and again", "keeps turning", "constant
steady mechanical motion through the whole clip"), then the style sentence
(the engraving, the hatching, the identical drawing style, the static
camera). The trap is the negative: Wan's default keeps invented hands and new
objects out, but a custom negative that drops "static" barely moves — keep
"static, still image, frozen, motionless, no movement" in it even though the
shot itself is a static camera.

```toml
[inputs]
workflow = "wan22-i2v"

[[inputs.image]]
name = "letria-anim-c"
image = "letria-plate.png"
prompt = "The large spoked flywheel of the antique printing press spins clockwise continuously, making several full turns, its spokes clearly rotating; the foot treadle pumps up and down again and again; the round ink disc on top keeps turning. Constant steady mechanical motion through the whole clip. The image stays a 19th-century copperplate engraving: fine black ink hatching on flat cream paper, identical drawing style in every frame. Static camera, nothing else changes."
negative = "static, still image, frozen, motionless, no movement, 3D render, CGI, photorealistic, metallic reflections, glossy metal, smooth shading, gradients, color change, oversaturated, camera movement, zoom, blur, text, subtitles, paper sheet, new objects, deformed machine, melting, morphing"
seed = 11
width = 1280
height = 736
length = 49
```

## Judging the result

`verify` opens every `<name>.png` with Pillow and passes when its pixel size
equals the entry's `width` and `height`, reporting both. Read the image
preview's `name`, `prompt`, `seed`, `width` and `height`, and open the PNG
in the image viewer to look at it: the size says the flow ran, the picture
says whether the prompt worked. Measured on an RTX 5060 8 GB (comfy 0.5.2,
one run, end to end): flux3-klein 3 min 26 s at 1344 × 768, flux2-klein-4b
3 min 38 s at 1024 × 576, flux2-klein-img2img 4 min 24 s at 1344 × 768;
z-image-turbo not measured yet.

A clip is a `video` kind: each entry writes `<name>.mp4`, and `verify` probes
it with FFmpeg and passes when its resolution, 24 fps and frame count (`49`
by default, about 2 s) equal the entry. In its preview, `length` is the frame
count and `fps` the rate. The lab's verdict on the three approved clips:
`pine-fog.mp4` (fog drifting between pine trees) and `cup-steam.mp4`
(steam rising from a ceramic cup, static camera) are the reliable pair —
something visible inside the frame moves — while `street-watercolor.mp4`'s slow
pan barely registered. All are in `examples/`, with `comparison.jpg` for
the two still models and `README-img2img.md` for the edit.

## Hugging Face token and the wait

The free flows need no token. The FLUX 3 flows (`flux3-klein`, `flux3-klein-edit`)
are gated: accept the licence on their Hugging Face page, then store your own
read-only token as the optional `huggingface-token` secret. The runner never reads
or prints it; facet core sends it only to huggingface.co. Without a stored token a
FLUX 3 pull fails with the refusal core explains.

A ComfyUI job waits at least 900 s and grows with the work: `60 + 2 × frames ×
steps × (width × height) / (1280 × 704)` seconds, frames being `length` for clips
and 1 for stills and edits (a 1280 × 704, 49-frame, 20-step clip waits 2020 s).
Above 10800 s the request is refused before anything is sent: ask for fewer frames
or steps, or a smaller size.

## Licences

The tool is ComfyUI (GPL-3.0-or-later); the runner's own dependencies are
Pillow (MIT-CMU) and imageio-ffmpeg (BSD-2-Clause). Eleven of the thirteen
manifest models — the Z-Image Turbo unet, the FLUX.2 klein 4B unet,
the Wan 2.2 TI2V 5B unet, their three VAEs, the Qwen clip the Z-Image and FLUX.2
flows share (one file, listed for both), the Qwen3-VL 4B clip the FLUX 3 flows
load, the UMT5 clip Wan loads and the
FastWan LoRA — are Apache-2.0, commercial use allowed, and no acceptance is
needed. The other two — the FLUX 3 Image Klein unet and its VAE — are
FLUX-Kommunity-NC: non-commercial, with commercial output generation only
for qualifying users under US$5M/yr revenue, and acceptance required.
Every receipt carries its flow's `license` (`model`, `spdx`,
`commercial_use`), so the tier travels with the asset: a receipt naming
`flux3-klein-unet` is capped, one naming `flux2-klein-unet` is not. For
uncapped commercial stills pick `workflow: "flux2-klein-4b"` explicitly; for
an uncapped edit, `workflow: "flux2-klein-img2img"`. `doctor` flags the capped rows as its `licenses` check.

## Pitfalls

- One heavy job at a time. Check `nvidia-smi` first: a second model on the
  same GPU overflows memory and takes minutes.
- The ComfyUI checkout and its models come from `facet pull comfy`; a
  missing checkout fails with `facet pull comfy` as its fix.
- Seeds are part of the result: change only the prompt to explore, then keep
  the seed of the image you approved.
- No klein flow carries a scheduler or a shift: setting either knob there
  fails with the client's unknown-key error before the server starts. Set
  `steps`, `cfg` and `sampler` on a klein entry; all five knobs work on
  the Wan flows. A `bbox` set on a `flux2-klein-4b` still or an edit using
  `workflow: "flux2-klein-img2img"` fails the same way: those graphs carry
  no boxes input.
- Generated images hold no text or data: no caption, captions, chart, graph,
  label, labels, letter, letters, logo, sign, text, title, word, words — even
  negated ("no text") or inside a phrase ("folded letter"). The prompt
  pattern refuses those words anywhere, any case; digits stay allowed, so
  "85mm lens" passes.
- The edit and clip flows upload the reference or each first frame to the
  server's `/upload/image` before running; the log prints one
  `<file> uploaded as <name>` line per upload.

Sources for these rules, with their licences, are in
`skill/references/sources.md`.
