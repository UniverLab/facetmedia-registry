# Sources

The vectorization rules in `SKILL.md` rest on these public sources. Everything
is a paraphrased fact or practice.

| Source | URL | Maintainer | Licence | Taken |
|---|---|---|---|---|
| Unlimited-SVG GitHub | https://github.com/baidu/Unlimited-SVG | Baidu ERNIE Multimodal Team | MIT | Multimodal image-to-SVG model with DeepEncoder compression and an MoE decoder activating ~0.5B parameters per token in BF16, generating structured `<g>`, `<path>`, and `<text>` SVGs. Paraphrased. |
| Unlimited-SVG Model Card | https://huggingface.co/baidu/Unlimited-SVG | Baidu ERNIE Multimodal Team | MIT | Prompt `<image> SVG:` and `transformers` usage on `baidu/Unlimited-SVG` for diagrams, charts, UI screenshots, and complex images. Paraphrased. |
| Hugging Face transformers | https://github.com/huggingface/transformers | Hugging Face | Apache-2.0 | `transformers.pipeline("image-text-to-text", ...)` interface for lazy model loading and generation. Paraphrased. |
| SVG 1.1 specification | https://www.w3.org/TR/SVG11/ | W3C | W3C Document License | Root `<svg>`, grouping `<g>`, path `<path>`, and editable `<text>` elements for scalable vector graphics. Facts only. |
