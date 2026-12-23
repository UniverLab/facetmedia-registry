# lavasr sources

One row per source the skill text relies on, with the URL, maintainer and
licence as the upstream metadata states them, and what was taken from it.

| Source | Maintainer | Licence | Taken |
| --- | --- | --- | --- |
| https://github.com/ysharma3501/LavaSR | Yatharth Sharma | Apache-2.0 / MIT | Pinned checkout `33ac040892519c1bb4aed7eb32e79af51cc29e2a`, `LavaEnhance2` and `FastLRMerge(device, cutoff, transition_bins=1024)` CPU API, 16 kHz internal resampling, 1.28 s batch helper, and dual Apache-2.0 (`LICENSE`) / MIT (`pyproject.toml`) licence record. |
| https://huggingface.co/YatharthS/LavaSR | Yatharth Sharma | Apache-2.0 | Pinned model snapshot `b98dc8be472da45ab7b6346ad7997e1dfeb5911d` (`119844387` bytes), `enhancer_v2/` and `denoiser/denoiser.bin` directory layout. |
| https://github.com/langtech-bsc/vocos | LangTech BSC | MIT | Diff against PyPI `vocos==0.1.0`: `MelSpectrogramFeatures` keyword arguments (`f_min`, `f_max`, `norm`, `mel_scale`) and `safe_log` `clip_val=1e-5` mirrored by the runner shim. |
