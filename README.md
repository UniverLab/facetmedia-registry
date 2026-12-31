<p align="center">
  <img src="https://raw.githubusercontent.com/UniverLab/.github/main/assets/banner-facetmedia-registry.svg" alt="facetMedia Registry"/>
</p>

<p align="center">
  <a href="https://github.com/UniverLab/facetmedia-registry/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/UniverLab/facetmedia-registry/ci.yml?branch=main&style=for-the-badge&label=CI" alt="CI"/></a>
  <img src="https://img.shields.io/badge/Status-Beta-E8C547?style=for-the-badge" alt="Status"/>
  <a href="https://github.com/UniverLab/facetmedia"><img src="https://img.shields.io/badge/Core-facetMedia-E8C547?style=for-the-badge" alt="Core"/></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache--2.0-2E8B57?style=for-the-badge" alt="License"/></a>
</p>

This repository holds facetMedia's **packages** and **viewers** apart from the
core ([UniverLab/facetmedia](https://github.com/UniverLab/facetmedia)), so a new
tool can arrive without a facet release. A **package** is one directory under
`packages/` with its `package.toml` manifest; a **facet** is the domain it
belongs to (`voice`, `audio`, `image`, `video`, `cad`, `text`,
`presentation`, `publish`) — Kokoro (speech) and Whisper (transcription) are
both `voice` — and the **kind** is the kind of asset a capability writes
(`audio`, `text`, `cad`, `post`, ...), which picks the preview schema
([`schemas/preview/`](schemas/preview/README.md)) and the viewer
(`viewers/<kind>/`).
facet downloads this registry at a **pinned commit** (`facet update`) and
reads `index.toml`, `packages/<name>/`, `lib/<name>.py` and
`viewers/<name>/` from that snapshot, offline; the formats are defined by
the core:
[registry](https://github.com/UniverLab/facetmedia/blob/main/docs/registry.md),
[skill](https://github.com/UniverLab/facetmedia/blob/main/docs/skill.md),
[preview](https://github.com/UniverLab/facetmedia/blob/main/docs/preview.md).

## Packages

| Facet | Package | What it does |
|-------|---------|--------------|
| audio | acestep | Instrumental beds from an English caption with ACE-Step 1.5, 30 s per piece or up to 300 s with `target-duration` chaining one 30 s render, reproducible from a seed with optional tempo, key, metre (one of 2/4, 3/4, 4/4 or 6/8), steps and guidance over the tier's defaults, rendered on ComfyUI's own ACE-Step 1.5 nodes, retried with the next seed on interior silence, checked by duration, peak and interior silence |
| audio | ffmpeg | Clean, normalise, mix, convert and add a room reverb (small or medium) or an accent echo marking a quote (whole clip or a time window) to audio clips with FFmpeg, with loudness and duration verified |
| audio | deepfilter | Studio-grade 48 kHz neural voice noise suppression on CPU with the pinned DeepFilterNet3 static binary, checked by duration, peak and loudness |
| audio | lavasr | CPU-first vocal restoration and bandwidth super-resolution (8 to 48 kHz with optional denoise) via LavaSR v2, preserving source channels and duration with verified receipt and Apache-2.0 / MIT license record |
| audio | audio-separator | CPU stem separation (2, 4, and 6 stems) with BS-RoFormer, Mel-Band RoFormer, and Demucs v4 via `python-audio-separator`, using SHA-256 verified pinned models, MIT license record, and stem count/duration/peak/loudness verification |
| audio | moss | Described sound effects from an English description with MOSS-SoundEffect v2 on a staged CPU/GPU memory path, about 40 s per effect at 100 steps, at most 30 s, levelled with FFmpeg (rumble filter, compression, loudnorm, 0.89 limiter and up to four trim passes) to a loudness target (default -23.0 LUFS), reproducible from a seed with optional steps and guidance over the defaults, checked by integrated loudness |
| audio | earshot | Deterministic offline SFX and foley cues from an English description rendered in pure Python with NumPy (no model, zero VRAM, `EARSHOT_OFFLINE=1` socket guard), covering `chime`, `ambience`, `sweep`, `impact`, `click` and `texture` fallback families, at most 30 s at 48 kHz mono, normalised with `audiopreview` to `target-lufs` (default -23.0 LUFS, -1.0 dBFS peak cap) and reproducible from `seed` (default 0), checked by integrated loudness |
| cad | cad | 3D parts and 2D plans from CadQuery or ezdxf scripts, plus the glTF the script writes for blender, checked by exact solid count, volume and bounding box and by a DXF audit that requires set and consistent header units and every referenced layer, linetype and text style defined; `cad.sheets` plots one layered DXF into scaled plan sheets — a multi-page PDF and a PNG per sheet on A4–A0 paper, with a runner-drawn title block, `fit` to the largest standard scale or an `invalid_input` refusal naming the layer and handle; and `cad.extrude` turns closed DXF wall polylines into a metre OBJ model with per-layer or per-window heights and wall openings, checked by a closed-mesh OBJ re-read |
| cad | freecad | Workshop drawings from 3D parts through a host FreeCAD's scripted `freecadcmd` (TechDraw, assemblies, FEM, opening a part by hand), with script failures reported, returning the drawing PDF plus its SVG sheets, previewed page by page; the host app is never installed (`freecad.path` or `FREECAD_EXE`) |
| cad | terrain | Topographic contour lines and terrain mesh (`terrain.contours`) from anonymous HTTPS range reads of Copernicus DEM GLO-30 tiles around `(lat, lon)` ± `radius-m`, projected to local UTM or an optional projected `epsg` and shifted to `(0, 0)`, with optional 3×3 box smoothing and bilinear resampling (`resample-m`) for contours and mesh while site metrics come from the raw DEM, `contourpy` contours on `C-TOPO-MAESTRAS`/`C-TOPO-CURVAS`, height labels on `C-TOPO-COTAS`, an OBJ mesh and a JSON sidecar carrying attribution and approximation/nearly-flat warnings; and parcel boundaries (`terrain.parcel`) from `points`, `kml` or `geojson` outer rings (reprojecting named GeoJSON `crs` members to WGS 84 and validating WGS 84 bounds) projected to a GeoJSON-declared projected EPSG when present, an explicit `epsg`, or otherwise local UTM, and drawn as a closed `LWPOLYLINE` with side lengths on `C-LOTE`, checked by a DXF audit, layer, height and JSON agreement verify |
| cad | sculta | Watertight 3D parts from a Sculta-Pipe script (`.pipe` plus `name`) rendered by the pinned per-platform Sculta 0.4.7 binary: STEP AP214 B-rep plus GLB, STL, OBJ and an SVG blueprint, checked by solid count, volume and bounding box with tolerance verify, and a four-view preview; CPU-only |
| cad | bob | PBR path-traced stills and light animations from a Sculta-Pipe script (`.pipe` plus `name`) rendered by the pinned Bob 1.3 binary on CPU: PNG still plus GIF or Y4M animation, checked by geometry and animation verify; experimental, Linux x86_64 only, opt in with `experimental = true` |
| cad | f3d | Headless 3D render previews (`glTF`/`GLB`, `STEP`, `STL`, `OBJ`, FreeCAD `.FCStd`, `IFC`, and `LAS`/`LAZ` point clouds) rendered to verified PNG images (`1280×720` default, `64..4096`, `up`, `solid` or `transparent` background) with the pinned F3D 4.0.1 binary (**BSD-3-Clause**) on CPU, no Blender required |
| image | blender | Scenes and animations from the agent's own Blender Python script through a host Blender (Cycles on the GPU for a still, Eevee for an animation), with facet owning only the output settings, plus three editable examples — a daylight study photo, a studio product shot and a camera orbit — and shared CC0 Poly Haven skies, textures and models fetched once into the models dir and re-checked by their receipt; and `blender.views` renders named aerial, pedestrian, axo and camera views of an OBJ or GLB model in clay or colour with no script, warning when terrain or an extra object stands in front of a camera or pedestrian view |
| image | canvas | A person marks up any image on an Excalidraw canvas served on loopback by the package (or edits an Excalidraw vector scene via `scene`, alone or over a locked image, with optional locked reference grid axes via `grid-x`, `grid-y` and `grid-snap`; dark mode by default or light via `theme`, English or Spanish, Save round/Done/Clear with `Done` auto-saving unsaved marks or finishing with 0 rounds, at most 20 rounds kept in `<name>.review.json` with one `<name>-<round>.png` each), and `canvas.marks` reads one round back as arrows, lines, text, strokes and shapes in a chosen unit, scale and origin (plus `ref` axis/bay placement when a grid is set and `ag-grid-*` overlays omitted); the gallery offers a `Mark up` button on image cards |
| image | comfy | Stills, reference-guided edits, clips and motion drafts with ComfyUI's z-image-turbo, flux2-klein and wan22-i2v flows, and edits with the free Apache-2.0 flux2-klein-img2img (the default), or flux3-klein and flux3-klein-edit by naming them (FLUX Kommunity licence, with an optional Hugging Face token to download), checked by pixel size and video probe |
| image | comfy-xl | Stills, reference-guided edits, clips and motion drafts on a 24 GB GPU with ComfyUI's z-image, qwen-image-edit (Qwen-Image-Edit-2511, Apache-2.0) and wan22-i2v-14b flows (Apache-2.0 default), plus an opt-in `ltx-2.5` (LTX-2.5 22B) clip flow with synchronized audio and multishot in one pass (LTX-2.x Community License, non-commercial above US$10M/yr revenue; 24 to 32 GB VRAM, `doctor` `ltx_vram` refuses below 24 GB and names `wan22-i2v-14b`), plus SeedVR2 3B int8 (Apache-2.0) diffusion restoration of degraded images and clips (`comfy-xl.restore`, `comfy-xl.restore-clip`, at least 18 GB VRAM with RelayVSR X2 as the fallback below that), checked by pixel size, edit aspect/identity (when the source is present) and video probe, with per-asset license records (including `terms_url` when set) and a fail-closed `doctor` `licenses` check flagging the LTX-2.x Community cap (not yet run on a 24 GB GPU) |
| image | pillow | base convert/resize/contact-sheet ops and deterministic CPU photo retouching (aspect crop, rotate/flip, autocontrast, color grading, sharpening, border framing), applying EXIF orientation on open so phone photos come out upright |
| image | rembg | Alpha cutouts from photos with rembg/U2NetP on CPU (plus `decontaminate`, `matting`, `birefnet`, `birefnet-hr` and `ben3` edge modes; `birefnet-hr` runs native 2048×2048 matting with no silent resize, MIT asset license record, `native_resolution` alpha-fidelity `verify` and a `doctor` `birefnet-hr-weights` sha256 check), plus a checkerboard preview for edge review, transparent `.webm` video cutouts via `rembg.video` (BEN3 plus host `ffmpeg`), and clean flat paper for photographed plates, where the object keeps its original pixels and stains and torn corners become even paper |
| image | vtracer | Crisp raster images (PNG, JPEG, WebP) traced into clean deterministic SVGs on CPU with VisionCortex VTracer, checked by SVG parse and path count |
| image | unlimited-svg | Complex images and diagrams semantically vectorized into clean editable SVGs on CPU with Unlimited-SVG (MoE, 0.5B active BF16) via `transformers`, explicit opt-in beside `vtracer`, checked by SVG parse and editable `<path>`/`<text>` counts, MIT license record |
| image | svganim | Self-contained animated SVGs baked from a Node script and its data, with every label drawn as a path by the pinned opentype.js and CSS @keyframes for the motion, plus a 2x PNG of the first frame rendered by sharp; no browser, plays inside an `<img>` on GitHub and embeds in HyperFrames |
| image | upscale | 2x and 4x image super-resolution (PNG, JPEG, WebP) with SeedVR2 3B int8 via ComfyUI (long side capped at 3072, plus SPAN, RealPLKSR and HAT through Spandrel when torch is installed), and single-step 2x video super-resolution (`upscale.video`) with RelayVSR X2 INT8 via ComfyUI (`steps=1`/`cfg=1` enforced with no multi-step fallback, Apache-2.0 asset license record, exact 2x resolution/frame-count/fps/container verification, video preview, and fail-closed doctor checks; the package needs a GPU because it starts ComfyUI for the still and video models) |
| image | d2 | Architecture, sequence, class and ER/SQL diagrams to verified SVG and PNG from `.d2` sources with the pinned D2 0.12.0 Go binary and its bundled open ELK layout engine, fully offline, no browser |
| image | byok-openai | Experimental, explicit opt-in paid still generation (`byok-openai.generate`) with OpenAI GPT Image models (`gpt-image-2.5-flare` default, `gpt-image-2.5-sunburst`) on your own API key (`byok-openai-api-key`), billed to your OpenAI account; optional reference images, edit with a mask and background; stdlib HTTPS only; the price table `prices.toml` quotes the per-image cost by model, quality and size (prices dated 2026-12-23), `comfy.still` stays the local default |
| image | byok-google | Experimental, explicit opt-in paid still generation (`byok-google.generate`) with Gemini image models (`gemini-nano-banana-3` default, plus `gemini-nano-banana-2.1`, `gemini-3.1-flash-lite-image`, `gemini-3.1-flash-image`) on your own API key (`byok-google-api-key`), billed to your Google account; optional reference images, aspect ratio, background, edit with a mask and thinking level; stdlib HTTPS only; the price table `prices.toml` quotes the per-image cost by model and size (prices dated 2026-12-24), `comfy.still` stays the local default |
| presentation | deck | Paginated PDF slide decks plus one PNG per page from a single HTML file with `@page` sizing and one break per slide, rendered through the pinned Chromium that `facet pull` installs once (~200 MB, shared by the three packages) with one clipped screenshot per page and page counts and text read by the bundled pdf.js, optional speaker notes carried into the preview, which the slides viewer presents as a player with an audience window and a presenter view, a presenter build from the same file with one speaker note per slide, written as a self-contained speaker-view page plus its notes companion without serving or opening, and one-page pieces (infographics and posters) from HTML + CSS + SVG exported to a single-page PDF plus its page-01.png; page count verified against the rendered pages |
| presentation | mermaid | Diagrams to SVG and PNG from `.mmd` files with the pinned mermaid-cli and the pinned Chromium that `facet pull` installs once (~200 MB, shared by the three packages), style in the YAML header, architecture-beta groups, services, port arrows and bundled plus Iconify icons |
| presentation | charts | Publication-grade editorial data charts (bar, horizontal bar, line, scatter) from tabular CSV or JSON data to verified PNG or SVG with matplotlib and Pillow on CPU, zero chartjunk, single accent token, preview, doctor, skill and bundled example |
| text | ascii | ASCII art from images, figlet banners in any pyfiglet or figlet.js font, and the full font list with its source plus a contact sheet of every font |
| text | recipes | Complete-piece recipes that chain existing packages into ordered plans — narrated explainer video, architectural render, voiced material with music and tool demo — as data a stdlib-only `plan` answers, plus a stdlib-only `status` that reports each step as done, missing or stale with the next step to run |
| text | letria | Long documents (reports, articles, theses) to verified PDF with real pagination, footnotes, indexes, bibliography and math via the person-installed letria binary, with per-page PNG previews |
| text | typst | Deterministic documents, technical reports, Lilaq scientific plots and Touying slides rendered in milliseconds with the pinned Typst 0.15.1 Rust binary and pypdfium2/Pillow previews, without Chromium |
| text | pdf-ops | Deterministic CPU PDF manipulation with pikepdf and pypdfium2: merge PDFs in order, split page ranges, recompress and linearize, rasterize pages to PNGs for visual inspection, stamp a signature image onto a page at a given position, burn text strings or rectangular regions out of a PDF irreversibly, and overlay invisible OCR text on scanned pages in English or Spanish |
| text | markitdown | Instant Office-to-Markdown conversion on CPU with the pinned MarkItDown distribution (docx, xlsx, pptx), preserving headings, tables and lists with no models and no GPU, verified on structure rather than size |
| text | docling | Structured PDF extraction (headings, reading-order hierarchy, and tables) to Markdown and Docling JSON with the pinned Docling distribution, CPU-first with optional CUDA GPU acceleration, verified on table fidelity and hierarchy |
| voice | kokoro | Narration from text on CPU (Spanish and English), checked by transcription and silence |
| voice | qwen3tts | Spanish-first narration with Qwen3-TTS 0.6B/1.7B stock voices and consented 3-second cloning, checked by transcription |
| voice | whisper | Transcripts and subtitles from audio on CPU, checked by confidence or reference text |
| voice | senko | Ultrafast offline speaker diarization on CPU with JSON and RTTM output, checked by speaker labels and boundaries within 0.15 s; mixed speech is one flagged segment and never split, MIT license record |
| voice | pyannote | High-accuracy speaker diarization on CPU with the gated pyannote community model, JSON and RTTM output, and an exclusive Whisper/Cohere cross mode for word-level attribution, MIT code with gated model record |
| voice | whisper-subs | Readable SRT and VTT subtitles from a whisper JSON sidecar, shaped from word timings to common readability limits (about 20 cps, 42-char lines, at most 2 per cue, 0.8–7 s cues) and verified against them — no model, no transcription; the `.vtt` export whisper does not write |
| voice | cohere-transcribe | Transcripts and subtitles from audio on CPU in float32 with the Cohere Transcribe 2 Nano (default) or large model through Hugging Face transformers, checked by timed words and reference text, plus `align` to time a known script against its audio with the words it could not time listed |
| voice | voicestudio | Narration from text through a facet-managed VoiceStudio backend with the voxcpm2, omnivoice or cosyvoice engine, checked by transcription, clip length and silence, with seed regeneration on voxcpm2 and omnivoice (cosyvoice takes no seed and runs once) |
| voice | voicecorpus | Clean single-speaker clips (7–30 s, 24 kHz mono 16-bit PCM WAV) cut from a long recording by voice similarity to a reference clip, with a corpus manifest and similarity verification |
| voice | byok-tts | Explicit opt-in paid narration (`byok-tts.speak`) with ElevenLabs `eleven_multilingual_v2` on your own API key (`byok-tts-api-key`), stdlib HTTPS only; dry run quotes cost ($0.30/1,000 chars) with no credentials, `kokoro.speak` stays the local default |
| voice | byok-stt | Explicit opt-in paid transcription (`byok-stt.transcribe`) with Deepgram `nova-3` on your own API key (`byok-stt-api-key`), stdlib HTTPS only; dry run quotes cost ($0.0043/min) with no credentials, `whisper.transcribe` stays the local default |
| video | demostage | Terminal demo gifs and an animated SVG recorded headlessly from a hand-written `demo.toml` score with the person-installed `demo` binary, checked by a gif probe and the svg size; `capture` is excluded because it needs an interactive terminal |
| video | hyperframes | MP4 clips, looping GIFs and alpha-channel MOVs from checked HTML+GSAP compositions with the pinned HyperFrames CLI, optionally with Mermaid diagrams animated by GSAP, a Three.js scene that turns an embedded CAD model on a camera orbit, a hand-drawn SVG character that speaks with Rhubarb mouths timed to the voice, or a narrated piece assembled from voice clips that start at their own times, a music bed at a set volume under them and whisper subtitles; checked first and verified by the tool's lint and an ffprobe probe, failing when lint reports error findings and when a narrated or speaking-character video has no audio stream; the runner brings those two to a loudness target (default -14 LUFS) that verify re-measures, within ±1 LU with true peak at or below -0.5 dBTP; ffmpeg comes from facet's pinned GPL-3.0 build |
| video | rhubarb | Mouth cues X..H for a drawn character, timed to a voice clip from the text it says, with the phonetic recognizer of Rhubarb Lip Sync 1.14.0, writing mouths.json checked by cue count, mouth letters, a first cue at 0, strictly increasing cue starts, and a last cue ending at the voice's measured duration within 0.01 s; the pinned Linux ELF zip; about a second for a 10 s clip |
| video | video-ops | Deterministic CPU video editing with the bundled imageio-ffmpeg binary: H.264/AAC transcode (CRF, scale, trim), audio muxing without video re-encoding, still frame extraction, concat with xfade/acrossfade transitions, libass subtitle burning, eq/fade color grading, alpha/PiP overlays, timelapse/slow-motion speed changes, vertical/square reframing, silence jumpcut removal with .cuts.json EDL, top-N highlight clips cited to whisper transcript timestamps with titles and scores, and stylized visual FX, checked by stream probe and Pillow image size |
| video | audiogram | Audio-reactive waveform or frequency-bars MP4 over an editorial card or cover image from any FFmpeg-decodable clip, rendered with NumPy, soundfile and Pillow through the bundled imageio-ffmpeg binary, checked by stream probe, dimensions, duration and frame motion |
| video | shorts | Narrated vertical 9:16 shorts from a script and media with burnt-in word captions, a cover frame and a provenance record, rendered with NumPy, soundfile and Pillow through the bundled imageio-ffmpeg binary, checked by stream probe, dimensions, duration, cover and record; stock proxies cut the edit and resolve to the heavy file at render through the proxy ficha |
| video | stock | Licensed stock video and images from the Pexels and Pixabay catalogues, fetched with the license (SPDX id, commercial use, redistribution, modification, accepted-by) recorded in each asset's `<asset>.facet.json` beside sha256 and provenance; `stock.proxy` downloads a lightweight editing proxy (720p video, sample image) with the ficha intact and the heavy URL recorded, and the final render resolves each proxy to its heavy file; `verify` checks the piece's use (commercial, network, modify) against each ficha, blocking on a forbidden use or a missing ficha and writing `prepublish-receipt.json` when every asset passes |
| publish | bluesky | Text, images, video and threads, plus plain reposts and quote reposts with a comment (`bluesky.repost`), on the lab's Bluesky brand account through the AT Protocol, with a read-back check after the send |
| publish | x | Text, images, video and threads, plus plain reposts and quote reposts with a comment (`x.repost`), on the lab's X brand account through the X API v2, with the cost shown before the send and a read-back check |
| publish | youtube | One video to the lab's YouTube brand channel through the YouTube Data API, private by default — or uploaded private and scheduled for public release with `publish-at` — with AI disclosure from provenance, optional title and audio language tags, an optional playlist of the channel and a captions file, and a read-back check of each; `youtube.edit` corrects a published video's title, description, tags, thumbnail, playlist and captions in place, without uploading it again, with a dry run that shows each field as old to new |
| publish | tiktok | One video or a photo set to the lab's TikTok account inbox as a draft through the Content Posting API, with a read-back check |
| publish | instagram | An image, a reel, a story or a carousel (up to twenty items, the shape decided by the `media` array and the `story` flag, a reel with an optional `cover` image or `cover-at` instant; a Unified Login video with no cover uploads from disk with no bucket) to the lab's Instagram professional account through the Instagram API with Unified Login (`instagram.post`), with a dry run that shows the post before the OK, the publishing quota checked before upload, the staged objects deleted afterwards, and a receipt with the permalink and a read-back check; `instagram.metrics` reads a published post's insights into `<name>.json` on a Unified Login account with `instagram_manage_insights`; also the stored access token, signed in with `facet auth login instagram` (a unified token is validated, an older connection's token is renewed in place), and `doctor` at quick and full depth (the full depth reads the account type) |
| publish | linkedin | Text with images, or a reshare with optional commentary (`linkedin.reshare`), to the lab's LinkedIn organization account through the Posts API, with a read-back check |
| publish | linkedin-member | Text with images or an MP4 video to the owner's personal LinkedIn profile through the Posts API, plus reshares of existing posts with optional commentary, with a read-back check when permitted |

## How facet uses this repository

`facet update` downloads this repository, resolves the ref to one exact commit
and keeps that commit as an immutable snapshot under `FACET_HOME`; every later
command (`facet pull`, `facet run`, `facet preview`, `facet skill`,
`facet doctor`) reads that snapshot, offline. `index.toml` lists the package
directories facet knows about and names the facets, each with an English and a
Spanish label a site can show. It also declares `min_facet`, the oldest facet
that can read this registry. (`facet registry validate` is the exception: it
validates the registry directory you give it, which is how CI reads a
checkout.) Because the commit is pinned, an unpublished package reaches
machines only once a pull request merges to `main`.

## Bundled examples

Every capability of every package ships at least one example piece under
`packages/<name>/examples/`: a `.toml` carrying a top-level
`capability = "<package>.<capability>"` key whose `[inputs]` validate
against that capability, with every file the inputs name beside it.
`facet example <capability>` copies the piece and its files into a fresh
folder and prints the exact next command; `--run` also runs it there and
previews the first asset, so a person has a deliverable to look at right
away. Each package's README lists its examples under "## Bundled
examples". An example that needs the person's own material — a reference
voice, a 24 GB card — says at the top of its TOML what to replace, and an
example that needs another capability's output ships that output beside
it as a fixture, so it runs alone.

## Entry criteria

A package is merged when all of the following hold:

1. Its **facet**, declared in the manifest.
2. A declared **licence** for the tool and for every model
   (`spdx`, `commercial_use`, `requires_acceptance`).
3. An **output that `verify` can measure**.
4. Its own **`doctor` verb**: at `quick` depth (about 2 s, writes nothing) it
   checks imports, files and versions; at `full` depth (up to 30 s) it makes
   one throwaway output. Every failing check names its fix. `facet registry
   validate` rejects a runner without it.
5. Its **skill**, `skill/SKILL.md` in the core's format. An agent learns the
   package from `facet skill <package>`; skills are never installed into agent
   directories. `facet registry validate` rejects a package without a valid
   skill.
6. It **fits the reference machine** (8 GB VRAM, 19 GB RAM, one heavy job at a
   time) and says so in `requirements`; a package that needs more declares its
   real minimum, like the `vram_gb` of comfy-xl, and facet refuses a machine
   below it with an exact error.
7. A **`preview`** that writes the preview file of its kind; a kind without a
   preview schema and a viewer adds both in the same change — except a kind
   the core previews itself that needs no schema, like `document`, which the
   core serves through its viewer.
8. **No text or data inside generated images.**
9. **Heavy local tests run alone** on the lab machine.
10. **A bundled example for every capability** — a piece under
   `packages/<name>/examples/` that names the capability with a top-level
   `capability` key, validates against its inputs and ships every file it
   names beside it, so `facet example <capability> --run` works out of
   the box; CI enforces this for every capability in every manifest.

See [CONTRIBUTING.md](CONTRIBUTING.md) for the step-by-step, and
[packages/README.md](packages/README.md),
[viewers/README.md](viewers/README.md) and
[schemas/preview/README.md](schemas/preview/README.md) for the directory
layouts and the preview fields of each kind.

## Contributing

Any change under `packages/<name>/` bumps that package's `version`:
patch for fixes, minor for new inputs or capabilities, major for a
removed or renamed capability or input. CI enforces this with
`scripts/check-versions.py` — see [CONTRIBUTING.md](CONTRIBUTING.md)
for the step-by-step.
