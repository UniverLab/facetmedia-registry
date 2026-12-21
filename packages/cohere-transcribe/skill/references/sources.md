# Cohere Transcribe sources

One row per source the skill text relies on, with the URL, maintainer and
licence as the research report states them, and what was taken from it.

| Source | Maintainer | Licence | Taken |
| --- | --- | --- | --- |
| https://github.com/k2-fsa/sherpa-onnx | k2-fsa | Apache-2.0 (facts only, no wording taken) | The facts that speech recognition runs fully offline on-device, that the runtime is self-contained on onnxruntime, and that CPU-only execution needs no network. |
| https://k2-fsa.github.io/sherpa/onnx/index.html | k2-fsa | none stated in the fetched excerpt (facts only, no wording taken) | The fact that the offline recognizer decodes locally through onnx models, which is why the runner resolves the pulled snapshot's encoder, decoder and tokens files. |
