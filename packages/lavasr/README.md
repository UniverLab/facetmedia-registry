# lavasr — CPU-first vocal restoration and super-resolution

`facet run lavasr.restore` restores vocals and upsamples narrowband or
degraded speech (8–48 kHz) to 48 kHz with optional denoising on CPU using
[LavaSR v2](https://github.com/ysharma3501/LavaSR) (**Apache-2.0** repository
LICENSE / **MIT** `pyproject.toml` classifier). One capability,
`lavasr.restore`, in the **`audio`** facet, emitting `<name>.wav`
(`kind = "audio"`) and `<name>.receipt.json` (`kind = "text"`).

## Pinned source and model

The runner loads the `LavaSR` Python package from the facet-managed source
checkout pinned in `[engine.source]`, and reads model weights from the pinned
Hugging Face snapshot:

| Component | Pin | Licence |
| --- | --- | --- |
| Source checkout (`[engine.source]`) | `https://github.com/ysharma3501/LavaSR.git` @ `33ac040892519c1bb4aed7eb32e79af51cc29e2a` | Apache-2.0 / MIT |
| Model (`lavasr-v2`) | `YatharthS/LavaSR` @ `b98dc8be472da45ab7b6346ad7997e1dfeb5911d` (`119844387` bytes) | Apache-2.0 |

`commercial_use = true`, `requires_acceptance = false`. Both `Apache-2.0` and
`MIT` are recorded in every run's `<name>.receipt.json` and checked by
`verify`.

## Dependency note (`vocos`)

LavaSR upstream imports a forked `vocos` from Git. Because lockfile
vulnerability audits require pinned registry versions, `packages/lavasr`
declares PyPI `vocos==0.1.0`, and `runner.py` applies a targeted runtime shim
adding `f_min`, `f_max`, `norm`, and `mel_scale` to
`MelSpectrogramFeatures` plus the `1e-5` `safe_log` clip floor before loading
`LavaEnhance2`.

## CPU-only execution and channel handling

`lavasr.restore` runs strictly on CPU (`gpu = false`); there is no GPU path.
Source audio is decoded with bundled `imageio-ffmpeg` without downmixing to
mono, so mono stays mono and stereo stays stereo. Each channel is resampled to
`input-sr` (defaulting to the source rate clamped to `8000`–`48000`), then to
16 kHz, processed independently with `FastLRMerge(device="cpu", cutoff=input_sr // 2, transition_bins=1024)` and `LavaEnhance2(..., "cpu")`, clipped to
`[-1.0, 1.0]`, and written as 48 kHz 16-bit PCM WAV.

## Piece fields

| Field | Type | Required | Default | Notes |
| --- | --- | --- | --- | --- |
| `audio` | path | yes | — | source audio or video the bundled FFmpeg decodes |
| `name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; writes `<name>.wav` and `<name>.receipt.json` |
| `input-sr` | integer | no | source rate (clamped `8000`–`48000`) | assumed effective bandwidth sample rate |
| `denoise` | boolean | no | `true` | run the denoiser stage before 48 kHz enhancement |
| `batch` | boolean | no | `false` | process in 1.28 s batches, trimmed back to source duration |

Use `lavasr.restore` for bandwidth super-resolution (8–48 kHz) on degraded
recordings or TTS outputs; use `deepfilter.enhance` for dedicated 48 kHz
voice noise suppression. Follow either with `ffmpeg.normalize` when a
platform loudness target applies.

## Bundled examples

- `examples/restore.toml` — restores the synthetic 8 kHz fixture
  `examples/voice-low.wav` to `voice-restored.wav` at 48 kHz plus
  `voice-restored.receipt.json`.
