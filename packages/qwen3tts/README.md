# qwen3tts

Spanish-first narration with Qwen3-TTS: `facet run qwen3tts.speak`
writes WAV clips with the `0.6B` (about 1.8 GB VRAM) or `1.7B` checkpoint,
normalises their loudness, and verifies every clip by transcribing it back
with faster-whisper `small` on CPU and measuring the word error rate
against the text (threshold 5 %). It belongs to the **`voice`** facet and
writes the `audio` kind, so its clips show through the audio viewer.

Stock speakers come from the CustomVoice checkpoint (Serena, Vivian, Ryan,
Aiden, Uncle_Fu, Ono_Anna, Sohee, Eric, Dylan); every speaker narrates
Spanish and English. Zero-shot cloning loads the Base checkpoint instead:
a three-second `ref-audio` sample plus its `ref-text` transcript, and only
with `consent = true` from the voice's owner. Each cloned clip writes a
`<name>.receipt.json` consent trail beside the WAV.

Since 0.1.0 the pure text functions and the audio measurements come from
the registry's shared `lib/textnorm.py` and `lib/audiopreview.py` —
declared as `uses = ["textnorm", "audiopreview"]` and copied into the
environment as `facet_lib.textnorm` and `facet_lib.audiopreview` — so the
package no longer carries its own copies.

## Piece fields

The fields below are what `facet describe qwen3tts.speak --json`
reports for this manifest.

`qwen3tts.speak` — Spanish-first narration with Qwen3-TTS, checked by
transcription:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `voice` | enum | no | `Serena` | 9 Qwen3-TTS preset speakers; any speaker narrates any language |
| `language` | enum | no | `es` | `es`, `en` |
| `model-size` | enum | no | `0.6B` | `0.6B`, `1.7B` |
| `speed` | number | no | `1.0` | 0.5 – 2.0 |
| `target-lufs` | number | no | `-16.0` | −30 – −10, capped at −1.0 dBFS peak |
| `cache` | boolean | no | `true` | reuse verified clips |
| `ref-audio` | path | no | — | 3-second cloning sample; needs `consent` and `ref-text` |
| `ref-text` | string | no | — | transcript of the cloning sample |
| `consent` | boolean | no | `false` | owner's explicit yes to cloning |
| `instruct` | string | no | — | delivery direction; wins over `emotion` |
| `emotion` | enum | no | `neutral` | emotional colour when `instruct` is absent |
| `clip` | array | yes | — | one or more clips; each writes `<name>.wav` |

The engine is `qwen-tts` 0.1.1 driving the Qwen3-TTS checkpoints
(Apache-2.0), installed at pull time beside this locked set; the
verification model is faster-whisper `small`. The package environment
carries no GPL components.
