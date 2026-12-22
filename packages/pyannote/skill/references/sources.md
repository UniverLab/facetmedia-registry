# Sources

| Source | Artifact | License | Notes |
| --- | --- | --- | --- |
| https://github.com/pyannote/pyannote-audio | `pyannote-audio>=4.0,<5` | MIT | Neural diarization pipeline; the package loads `Pipeline.from_pretrained` lazily so `doctor` can report a broken environment. |
| https://huggingface.co/pyannote/speaker-diarization-community-1 | `pyannote-speaker-diarization-community-1` model | CC-BY-4.0 | Gated repo: terms must be accepted and an `hf-token` read token stored before the first download; commercial use allowed. |
| https://github.com/huggingface/huggingface_hub | `huggingface-hub>=0.28` | Apache-2.0 | Gated-repo access check (`HfApi().model_info`) behind the `doctor` `gated_access` check. |
| https://github.com/numpy/numpy | `numpy==2.5.5` | BSD-3-Clause | Signal framing for the WAV probe and duration math. |
| https://github.com/bastibe/python-soundfile | `soundfile==0.13.1` | BSD-3-Clause | WAV reading through `facet_lib.audiopreview`. |
| https://github.com/imageio/imageio-ffmpeg | `imageio-ffmpeg==0.6.0` | BSD-2-Clause | Bundled static FFmpeg that decodes non-WAV input. |
| https://github.com/csteinmetz1/pyloudnorm | `pyloudnorm==0.2.0` | MIT | Loudness dependency of the audio path. |
