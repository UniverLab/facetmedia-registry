# voicestudio

User-facing notes for the `voicestudio` package: `voicestudio.speak` (narrator engines), `voicestudio.clone` (a person's local clone) and `voicestudio.profile` (the local profile a clone speaks with).

The backend keeps a used engine loaded for up to 30 minutes after the last take (`OMNIVOICE_SIDECAR_IDLE_TIMEOUT_S=1800`), so takes of one batch and the verification after them reuse it instead of loading it again; its GPU memory stays held that long.

## Inputs

`voicestudio.speak` accepts optional inputs that tune generation and caching:

| Input | Type | Bounds / values | Default when omitted |
| --- | --- | --- | --- |
| `num-step` | integer | 1 to 128 | the engine default (`voxcpm2`: 10, `omnivoice`: 16) |
| `guidance-scale` | number | above 0, up to 20 | the engine default (2.0 on both engines) |
| `cache` | boolean | `true` or `false` | `true` (reuse a verified cached clip) |
| `accepted-words` | array of strings | words the person already heard and accepted | `[]` (a word missed by both listeners is suspect unless it is listed) |
| `lexicon-words` | array of strings | words with a phonetic entry for the voice | `[]` (each must name an entry of `lexicon/<voice>.toml`; a word with no entry fails as `invalid_input`) |

When a piece does not set `num-step` or `guidance-scale` they are omitted from the request, so each engine keeps its own default.

- Raise `num-step` for quality, lower it for speed.
- Raise `guidance-scale` when the voice drifts from the text.
- Set `cache` to `false` to bypass the verified-clip cache and force synthesis.
- List a word in `accepted-words` once the person has heard it and accepted it, so it never fails a clip again.

The clone engine (`cosyvoice`, used by `voicestudio.clone`) reads neither `num-step` nor `guidance-scale`; `voicestudio.clone` does accept `cache` (default `true`) and `accepted-words` (default empty). In the pinned VoiceStudio backend (`c2ef998`), `cosyvoice` also ignores seeds, so `voicestudio.clone` clips take no `seed` (passing `seed` is refused as `invalid_input` and omitted from backend requests), perform a single synthesis attempt per clip, and text or punctuation should be adjusted to vary pronunciation.

`voicestudio.clone` picks a profile installed in the backend and refuses, before synthesis and before any engine work, a `voice` whose row in `GET /profiles` carries the key `ref_text` present and empty: the profile was saved without its transcript, so recreate it with `voicestudio.profile`. A row without a `ref_text` key is accepted, since not every backend version reports it.

Example piece fragment:

```toml
[inputs]
voice = "narradora"
model = "voxcpm2"
language = "es"
num-step = 12
guidance-scale = 2.5

[[inputs.clip]]
name = "intro"
text = "In this laboratory we test an English voice."
seed = 7
```

## Pronunciation lexicon

Proper nouns and technical terms get one file per voice under the package's `lexicon/` directory (`lexicon/narradora.toml`), mapping each word as written to its phonetic spelling:

```toml
"LaTeX" = "latej"
"facetMedia" = "faset media"
```

A piece opts words in with the `lexicon-words` input (accepted by `voicestudio.speak` and `voicestudio.clone`); before synthesis the runner rewrites each clip's text with the voice's entries (longest match first, on word boundaries, so `LaTeXiano` stays intact). Words with no entry pass through unchanged, and a declared word the file does not name fails the run as `invalid_input` before any synthesis, naming the word and the voice. Entries are user data, not manifest: a voice with no file simply has no overrides.

## Making a profile (`voicestudio.profile`)

`voicestudio.profile` turns a 7–30 s reference recording into a local clone profile the backend keeps on this machine; `voicestudio.clone` then speaks with that profile's id. It takes:

| Input | Type | Required | Notes |
| --- | --- | --- | --- |
| `name` | string | yes | The profile name; the run writes `<name>.profile.json` beside the piece |
| `ref-audio` | path | yes | The reference recording, resolved relative to the piece; 7–30 s of neutral speech (a `voicecorpus.extract` clip works; see `voicecorpus.md`) |
| `ref-text` | string | no | The exact words spoken in the reference, empty by default |
| `instruct` | string | no | For a clone, changes cloned timbre and should stay empty; applies only to designed voices. Backend closed vocabulary (gender, age range, pitch, whisper). |
| `language` | enum | no | Profile language; `es` |

`ref-text` is trimmed and posted as the backend's `ref_text`. When it is empty, the runner transcribes the reference itself with the package's faster-whisper model, in the profile's `language`, and posts that transcript. A reference whose transcript is empty after trimming fails the run before any POST (`no recognisable speech`).

The receipt carries the posted `ref_text` and whether it was `given` or `transcribed`, and the run prints it as `REF_TEXT <name>: <source> <text>`.

## Length gate

Each attempt's duration is compared with the duration expected from its text:

- **Expected duration:** character count (Python codepoints of the full text) divided by the language's characters per second.
- **Rates:** copied into the package thresholds from the pinned backend's `services/speech_rate.py` table (Spanish `es`: 15.5 cps). The source file is named in the manifest thresholds.
- **Abnormal:** under 0.5× or over 2.0× the expected duration. Both ratios are declared thresholds in the manifest (`duration_min_ratio`, `duration_max_ratio`).

The length gate catches gross failures — a stuck loop, trailing noise, or swallowed words — not pacing. A clone's pace follows its reference speaker, so judge rhythm by ear.

## Verification and retries

The length gate and a silence check join the existing word-error loop, and a second faster-whisper listener (`medium`, loaded once per run like `small`) hears every clip too. Both listeners run on the GPU in `float16` when the free GPU memory read at that moment fits both listeners' manifest sizes plus a 1 GiB margin and the CUDA runtime libraries load (the pinned `nvidia-cublas-cu12` and `nvidia-cudnn-cu12` wheels are declared in the manifest so `facet pull voicestudio` shows them before pulling). Otherwise they fall back to the CPU in `int8` and print one line saying why: `VERIFY listeners on CPU: <reason>`. The device choice is made once per run and recorded as `properties.device` on `run` assets and `metrics.device` on `verify` entries. An attempt fails if any check fails:

- word error rate over `wer_max` (0.05),
- duration outside 0.5×–2.0× of the expected duration,
- a run of digital silence (all-zero samples) longer than 200 ms between the clip's first and last non-silent sample (a dropout, not a pause), or
- a suspect word: a word of the clip's text missed by both listeners.

On failure on `voicestudio.speak`, the clip is regenerated with `seed + 1`, up to 3 attempts total, using the same seed sequence as before. The last attempt is kept. A regenerate message names which check failed. On `voicestudio.clone` (`cosyvoice`), synthesis runs once per clip because `cosyvoice` ignores seeds in the pinned VoiceStudio backend (`c2ef998`); on failure a `VERIFY` message names which check failed and notes it is not retrying — adjust the text or punctuation to vary pronunciation. When any clip stays suspect, every clip is still synthesized and judged: the clips that pass are delivered with their records, and each suspect clip keeps its last take beside them as `<name>.suspect.wav`, marked as not accepted. The run then fails with one error naming every suspect clip, each suspect word and what each listener heard, and the path of each kept take, plus a `DETAIL` JSON block with the per-clip detail and the delivered clips' records. Fix a suspect word by changing how it is written or, once the person has heard it, accept it with the piece-level `accepted-words` list. The second listener adds the time of the medium model to each run.

A one-syllable unstressed function word of the clip's language (articles, prepositions, conjunctions and clitic pronouns such as «lo», «y», «a») that both listeners omit, hearing nothing in its place, is a warning rather than a failure: the clip passes and the result lists the word. The same word replaced by a different one, or any content word missed by both, stays suspect.

A word that a listener repairs because it knows it, such as «nihilismo» said «nijilismo», passes this check, so a clip that passes is not proof of a correct pronunciation and a person still listens to the words that matter.

`verify` reports failing duration, word error, dropout, or suspect word with `passed: false` and records the longest interior digital-silence run as `metrics.digital_silence_run_ms`; the run does not raise on a verification failure of this kind. Both verbs list warnings in `metrics.warnings` (and in the run record); a clip whose only misses are warnings passes.

`verify` skips any asset whose passing verification made by the same listener for the same file content is already recorded in `<FACET_HOME|~/.facet>/data/voicestudio/verify-cache.json` (keyed by the file's SHA-256). It returns the stored `metrics` (including `device`) with `already_verified: true`, avoids loading the listeners when every asset hits, and transcribes only new or changed files. Both passing `run` takes and passing `verify` results populate this record.

## Correcting a clone clip

The same text gives the same take: to correct a word the clone mispronounces, change how it is written. The spelling that is written is what is spoken, so keep the correct spelling for anything shown on screen, such as subtitles.

| As written in the script | What to write for the clone | What the clone said before |
| --- | --- | --- |
| `nihilismo` | `niilismo` | `nijilismo` |
| `heurística` | `eurística` | `cauristica` |
| `muellemente` | `muelle mente` | `mullirmente` |
| `beatífica` | `bea-tífica` | — |

They show three rules: drop a silent `h` between vowels when the clone reads it as a `j`; split an adverb or compound in two words; hyphenate a syllable the clone swallows.

These spellings worked for one cloned voice: they are a starting point, not a rule for every voice.

## Record

The run record keeps, for each clip as produced by the runner:

- the parameters used (including `num-step` and `guidance-scale` as sent, and the effective seed, which is `null` for `voicestudio.clone`),
- the expected and actual durations,
- the transcript and word error rate,
- the attempt count,
- `suspect_words` (empty when no word was missed by both listeners),
- `warnings` (unstressed words both listeners omitted; the clip still passed),
- `properties.device` (`cuda` or `cpu`, the device used by the verification listeners), and
- `properties.cached` indicating whether the clip came from the verified-clip cache.

When a piece omits `num-step` or `guidance-scale`, the request omits them so the engine uses its own default; the backend does not report the engine's effective default back.

## Clip cache

Identical synthesis attempts reuse a verified clip from `<FACET_HOME|~/.facet>/data/voicestudio/clip-cache` (keyed by engine/model version, voice, text, language, generation parameters, and seed — `null` for `voicestudio.clone`) instead of synthesizing again. Only a clip that passed verification when it was made is cached. During `run`, each take is still transcribed whether cached or not; a later `verify` reuses the passing verification record from `verify-cache.json` when the file content and listener match.

The cache is capped at 1 GiB per package, evicting the oldest entries first. Set `cache` to `false` on a `speak` or `clone` piece to bypass it, or delete the cache directory by hand to clear it.
