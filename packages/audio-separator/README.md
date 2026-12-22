# audio-separator — stem separation with verified models

`facet run audio-separator.separate` splits an audio or video track into 2, 4,
or 6 stems on CPU using `python-audio-separator` (`audio-separator[cpu]==0.49.1`)
and pinned weights with SHA-256 verification before first use. One capability,
`audio-separator.separate`, in the **`audio`** facet, writing **`audio`**
assets (`<name>-<stem>.<ext>`) with `license = "MIT"`.

## Supported models and stems

Every weight checkpoint and YAML config is pinned in `package.toml` with its
exact byte size, SHA-256 digest, and `MIT` license:

| Model key | Stems | Stem names | Pinned files |
|-----------|-------|------------|--------------|
| `bs-roformer` (default for 2) | 2 | `vocals`, `instrumental` | `bs-ckpt` (`639331213` B), `bs-yaml` (`2273` B) |
| `mel-band-roformer` | 2 | `vocals`, `instrumental` | `mel-ckpt` (`1007816988` B), `mel-yaml` (`1794` B) |
| `htdemucs` (default for 4) | 4 | `drums`, `bass`, `other`, `vocals` | `h4-yaml` (`21` B), `h4-th` (`84141911` B) |
| `htdemucs-6s` (default for 6) | 6 | `drums`, `bass`, `other`, `vocals`, `guitar`, `piano` | `h6-yaml` (`21` B), `h6-th` (`54996327` B) |

Exact SHA-256 pins are enforced in both `package.toml` and `models.py`. Silent
downloads are disabled: `verify_model_files` checks byte size and SHA-256
before staging, and `separate_stems` blocks `download_file_if_not_exists` on
both the `Separator` instance and class.

## Inputs

| Input | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `audio` | path | yes | — | Source audio or video file decoded via bundled `imageio-ffmpeg` |
| `name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; writes `<name>-<stem>.<ext>` |
| `stems` | enum | no | `"2"` | `"2"`, `"4"`, or `"6"` |
| `model` | enum | no | per `stems` | `bs-roformer`, `mel-band-roformer`, `htdemucs`, `htdemucs-6s` |
| `output-format` | enum | no | `"wav"` | `"wav"` or `"flac"` |

## Python API

`models.py` exposes `verify_model_files`, `stage_verified_model`,
`resolve_model`, and `separate_stems` for callers using the package directly:

```python
from pathlib import Path
from models import SeparationOptions, separate_stems

stems = separate_stems(
    Path("mix.wav"),
    Path("out"),
    "track",
    model_paths=lambda model_id: model_dir / model_id,
    stems=4,
    model="htdemucs",
    options=SeparationOptions(output_format="flac"),
)
```

## Bundled examples

- `examples/separate.toml` — separates the synthetic stereo fixture
  `examples/mix.wav` into 2 stems (`vocals` and `instrumental`) with
  `bs-roformer`.

## Licenses

`audio-separator`, Demucs v4, `pyloudnorm`, and all 8 pinned model artifacts
are **MIT** (`commercial_use = true`, `requires_acceptance = false`). Runtime
dependencies: PyTorch, `soundfile`, `numpy` (**BSD-3-Clause**),
`imageio-ffmpeg` (**BSD-2-Clause**), and bundled FFmpeg (**GPL-3.0-or-later**).
