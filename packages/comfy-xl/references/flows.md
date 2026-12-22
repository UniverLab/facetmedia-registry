# Flows

A **flow** is a ComfyUI API graph: a JSON object under `flows/` whose string
inputs written as `"$key"` are placeholders. Before each run the runner fills
them, in order, from the flow's own `params` first and then the piece's entry
(`runner.py::_values` / `_fill`): the entry wins over `params`, and a key
neither provides fails the run. The lab's `tools/comfy.py` called these
`"$clave"` entries; the registry writes `"$key"`.

The package ships seven flows, derived from the official ComfyUI templates
shipped with the pinned ComfyUI's `comfyui_workflow_templates_json` 0.11.78
and Comfy-Org's native SeedVR2 templates — the still, edit and restore sizes
open to 1344 × 768 and the clip and restore-clip sizes to 1280 × 704:

| Flow file | Capability | Models loaded |
|-----------|------------|---------------|
| `z-image.json` | `still` | Z-Image base unet, Qwen3 clip, Z-Image VAE |
| `qwen-image-edit.json` | `edit` | Qwen-Image-Edit-2511 unet (Apache-2.0), Qwen2.5-VL clip, Qwen-Image VAE |
| `wan22-i2v-14b.json` | `clip` | Wan 2.2 I2V 14B high- and low-noise unets, UMT5 clip, Wan 2.1 VAE |
| `wan22-i2v-14b-fast.json` | `clip` | The same, plus the high- and low-noise lightx2v LoRAs |
| `ltx-2.5.json` | `clip` | LTX-2.5 22B distilled unet, Gemma 4 12B clip, LTX video and audio VAEs (LTX-2.x Community, non-commercial above US$10M/yr; 24 to 32 GB VRAM) |
| `seedvr2.json` | `restore` | SeedVR2 3B int8 unet (Apache-2.0), SeedVR2 EMA VAE |
| `seedvr2-video.json` | `restore-clip` | SeedVR2 3B int8 unet (Apache-2.0), SeedVR2 EMA VAE |

The unet, clip, vae and LoRAs load by the filenames of the manifest models.

## Placeholders per flow

- `z-image`: `$prompt`, `$seed`, `$width`, `$height`, `$name`, `$steps`,
  `$shift`, `$cfg`, `$sampler`, `$scheduler`. Params: width 1344,
  height 768, seed 0, steps 25, shift 3, cfg 4, sampler `res_multistep`,
  scheduler `simple` (the template's own defaults).
- `qwen-image-edit`: `$prompt`, `$seed`, `$width`, `$height`, `$name`,
  `$steps`, `$cfg`, `$shift`, `$sampler`, `$scheduler`, `$image`. Params:
  image `""`, prompt `""`, name `"edit"`, width 1344, height 768, seed 0,
  steps 40, cfg 4, shift 3.1, sampler `euler`, scheduler `simple`. The
  source is scaled to the requested size, VAE-encoded as the edit latent and
  conditioned by `TextEncodeQwenImageEditPlus` reference latents.
- `wan22-i2v-14b`: `$prompt`, `$negative`, `$seed`, `$width`, `$height`,
  `$length`, `$steps`, `$cfg`, `$shift`, `$sampler`, `$scheduler`, `$fps`,
  `$image`, `$name`. Params: width 1280, height 704, length 49, seed 0,
  steps 20, cfg 5, shift 8, sampler `euler`, scheduler `simple`, fps 24, and
  Wan's own Chinese negative prompt as the default. The high-noise stage
  samples steps 0–10, the low-noise stage steps 10 to the end; overriding
  `steps` keeps that split, and both stages share every knob.
- `wan22-i2v-14b-fast`: the same placeholders plus `$lora_strength`.
  Params: the same size, length and fps with steps 4, cfg 1, sampler
  `euler`, scheduler `simple` and `lora_strength` 1.0; the high-noise stage
  samples steps 0–2, the low-noise stage steps 2 to the end.
- `ltx-2.5`: `$prompt`, `$negative`, `$seed`, `$width`, `$height`, `$length`,
  `$steps`, `$cfg`, `$shift`, `$sampler`, `$scheduler`, `$fps`, `$image`,
  `$name`. Params: width 1280, height 704, length 49, fps 24, seed 0,
  steps 8, cfg 1, shift 3, sampler `euler`, scheduler `simple`, negative
  `""`. LTX-2.5 22B distilled generates video and synchronized audio in one
  pass (`VAELoader` loads both VAEs, `LTXVEmptyLatentAudio` and
  `LTXVConcatAVLatent` build the joint latent, `LTXVSeparateAVLatent` splits
  the sampled output, and `LTXVAudioVAEDecode` feeds `CreateVideo`'s audio). Non-commercial
  above US$10M/yr revenue under the LTX-2.x Community License; needs 24 to
  32 GB VRAM (`doctor`'s `ltx_vram` names `wan22-i2v-14b` below 24 GB).
- `seedvr2`: `$image`, `$width`, `$height`, `$seed`, `$steps`, `$cfg`,
  `$sampler`, `$scheduler`, `$name`. Params: image `""`, name `"restore"`,
  width 1344, height 768, seed 0, steps 1, cfg 1, sampler `euler`,
  scheduler `simple`. No text encoder and no `shift`: uses native
  `SeedVR2Preprocess`, `SeedVR2Conditioning` and `SeedVR2PostProcessing`.
  Requires at least 18 GB VRAM (8 GB lab card cannot run it; doctor names
  RelayVSR X2 as the fallback).
- `seedvr2-video`: `$image`, `$width`, `$height`, `$seed`, `$steps`, `$cfg`,
  `$sampler`, `$scheduler`, `$name`. Params: image `""`, name
  `"restore-clip"`, width 1280, height 704, length 49, fps 24, seed 0,
  steps 1, cfg 1, sampler `euler`, scheduler `simple`. Uses native
  `LoadVideo`, `GetVideoComponents`, `SeedVR2Preprocess`,
  `SeedVR2Conditioning`, `SeedVR2PostProcessing`, `CreateVideo` and
  `SaveVideo`. Requires at least 18 GB VRAM (fallback: RelayVSR X2).

`$prompt`, `$seed`, `$width`, `$height`, `$length`, `$name` and the five
sampling knobs come from the entry; `$image` comes from an upload (below);
everything else comes from the flow's `params` unless the entry repeats the
key. The flow's value is therefore the default: a piece that sets no knob
renders exactly as before, and one the selected flow does not carry fails
with the client's unknown-key error before the server starts.

## Uploads

The edit, clip and restore flows declare `uploads` (`["image"]`): instead of a
value they take a local file. Before filling the graph the runner posts the
piece's `source` — or each clip / video-restore entry's `image` file — to the
server's `/upload/image` endpoint (the lab's multipart protocol, `overwrite`
set) and fills `$image` with the name the server answers, `subfolder/name` when
it names one. One upload serves every edit or image-restore entry; a clip or
video-restore uploads once per entry. The run prints `<file> uploaded as <name>`
— the file's name and the name the server stored — so the log shows what reached
the server.

## Clip length

`length` is frames at 24 fps and must be `4n+1` — 49, 121 — because the Wan
latent keeps one frame plus groups of four. The schema cannot express that,
so piece validation accepts any integer; an off-form length reaches ComfyUI
and fails the run as `runner_failed`.
