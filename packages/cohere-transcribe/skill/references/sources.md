# Cohere Transcribe sources

One row per source the skill text relies on, with the URL, maintainer and
licence as the package manifest states them, and what was taken from it.

| Source | Maintainer | Licence | Taken |
| --- | --- | --- | --- |
| https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano | Cohere Labs | Apache-2.0 (no acceptance needed) | The nano model's size class (450M parameters), its prompt with language and transcript mode, and its use through the transformers processor. |
| https://huggingface.co/CohereLabs/cohere-transcribe-2.0 | Cohere Labs | Apache-2.0 (no acceptance needed) | The large model's size class (2B parameters) and its word timestamp and word boundary heads used for alignment. |
| https://github.com/huggingface/transformers | Hugging Face | Apache-2.0 (facts only, no wording taken) | The processor and model calls the engine makes: the transcription request, generation with alignment logits, the encoder and the word-timestamp alignment. |
| https://pytorch.org | PyTorch | BSD-3-Clause (facts only, no wording taken) | The CPU wheels the environment installs from the PyTorch CPU index, so the package never needs CUDA. |
| https://github.com/PyAV-Org/PyAV | PyAV | BSD-3-Clause (facts only, no wording taken) | The audio decode and the resampling to 16 kHz mono that the engine performs before the model. |
