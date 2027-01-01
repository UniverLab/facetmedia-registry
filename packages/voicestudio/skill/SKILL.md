---
name: voicestudio
description: Narrate Spanish through a facet-managed VoiceStudio backend on the voxcpm2 or omnivoice engine, verifying every clip by transcription and regenerating it over 5 % WER.
---
# VoiceStudio

Voice text to WAV clips through a VoiceStudio backend. Two engines speak
the `narradora` clone: `voxcpm2` (Apache-2.0, the default) and `omnivoice`
(CC-BY-NC, the approved narrator engine). `voicestudio.speak` writes the
`audio` kind; `voicestudio.clone` speaks a person's own local profile on the
`cosyvoice` engine (Apache-2.0). `voicestudio.profile` makes that local
profile from the person's own samples; its recipe lives in the package README.

## When to use

- When the lab's narrator voice is the point. `omnivoice` is the engine the
  lab picked for naturalness; `voxcpm2` is the commercial-safe default.
- When you need narration already verified: the runner transcribes every
  clip with faster-whisper and regenerates the bad ones with another seed.
- The backend is facet-managed: facet pulls and starts VoiceStudio for each
  run, with its data under `<FACET_HOME>/data/voicestudio/`. For CPU-only
  narration without a backend, use `kokoro.speak`.
- When a person's own clone is the point: `voicestudio.clone` takes a local
  profile id and `cosyvoice`, only with the owner's permission. Two voices are
  two pieces (narrator on `omnivoice`, person on `cosyvoice`).

## Engines

Three engines were compared on 2026-10-13 with the same reference and the
same texts:

| `model` | Words wrong | First second (ref ~244 Hz) | Rest | Per clip | VRAM | Licence |
| --- | --- | --- | --- | --- | --- | --- |
| `omnivoice` | 0 % | 285-345 Hz, sharp attack | 237-253 Hz | ~3 s | ~3.9 GB | CC-BY-NC |
| `voxcpm2` | 0 % | 236-262 Hz | 225-246 Hz | ~20 s | ~4.3 GB | Apache-2.0 |
| `cosyvoice` | 0-3 % | 245-274 Hz | 211-223 Hz, lower | ~15 s | ~1.7 GB | Apache-2.0 |

The verdict was OmniVoice for naturalness: it is the approved narrator
engine, and its first second is the sharpest. VoxCPM2 finishes nearly tied —
it starts robotic and then sounds natural — and CosyVoice sounds somewhat
Spanish-from-Spain with the narrator, so it is the second voice at most.
All three are kept. The `narradora` clone came from a
`female, middle-aged, low pitch` design; its first reference opened with
"Hola, ¿cómo vas?", which gave a sharp start (~370 Hz) and a skipped first
sentence in 2 of 3 takes, and cutting it to neutral speech fixed it.

The person's cloned voice was tested with the same texts on all three
engines: 0 % wrong words and the same pitch as the real voice (body of
135-144 Hz against 136-140 Hz). In rhythm, OmniVoice speaks 14 % faster,
VoxCPM2 19 % and CosyVoice 5 %. The person chose `cosyvoice` for their
voice; the narrator stays on `omnivoice`.

For a commercial piece, use `voxcpm2` or `cosyvoice` (Apache-2.0); OmniVoice
is CC-BY-NC and commercial use is forbidden. One `.toml`, one engine: two do
not fit together on the GPU. XTTS was discarded first and deleted: it
sounded Spanish-from-Spain and robotic.

## Pieces

Two clips, the piece defaults once:

```toml
[inputs]
voice = "narradora"  # speak voices narradora; own cloned profiles speak via voicestudio.clone on cosyvoice; anything else fails with the recipe
model = "omnivoice"
language = "es"

[[inputs.clip]]
name = "intro"
text = "In this laboratory we test an English voice."
seed = 7

[[inputs.clip]]
name = "outro"
text = "The hypothesis held up."
seed = 11
```

Write proper nouns and brand names as they are pronounced in Spanish
(`fáset media`, not `facetMedia`): the verification transcribes the clip and a
name the engine reads letter by letter fails the word error rate, as
`facetMedia` -> `imedienta` did. Keep the real spelling for the subtitles.
Normalise numbers, units and symbols the same way before synthesis — spell
them out as spoken — so verification stays the backstop, not the first fix.

For recurring hard words, use the pronunciation lexicon instead of respelling
every piece: each voice owns a file under the package's `lexicon/` directory
(`lexicon/narradora.toml`, `"LaTeX" = "latej"`), and a piece opts words in
with the `lexicon-words` input (on `speak` and `clone`). The runner rewrites
each clip's text with the voice's entries before synthesis; a declared word
with no entry fails as `invalid_input` naming the word and the voice.

The first clip on an engine installs it (about 8 GB for `voxcpm2`, 13 GB for
`cosyvoice`); `cosyvoice` needs `g++` on the machine to build. A used engine
stays loaded and holds its GPU memory for up to 30 minutes after the last
take, so a batch and the verification after it reuse it instead of loading
it again.

Run a piece with `facet run voicestudio.speak <piece.toml> --out build/`;
every clip becomes `<name>.wav`. Each `voicestudio.speak` clip carries its own
`seed` — it is required, because the verification loop restarts a failed clip
with `seed + 1`. `voicestudio.clone` (`cosyvoice`) takes no `seed`: in the
pinned VoiceStudio backend (`c2ef998`), `cosyvoice` ignores seeds, so clone
clips perform a single synthesis attempt per clip (adjust text or punctuation to
vary pronunciation).

The `model` value is the manifest model id, and the core gates the piece on
it: only `omnivoice` pieces require the licence. The reference piece uses
`voice = "narradora"`, `model = "omnivoice"` and two clips.

## Cloning a voice

**Ask the owner first, always.** Cloning a person's voice needs their
permission: only clone from samples they gave you for it, and only with
their consent.

- The reference is 7-30 s of **neutral speech**. A reference that starts
  with a question or an exclamation contaminates the clone with a sharp
  attack and can skip the first sentence. The sweet spot is a short clean
  stretch at the end, around 10 s: clean seconds beat long noisy ones, and
  the recording paired with its exact transcript clones with the best
  fidelity.
- Give the transcript as `ref-text` (the exact words spoken in the
  reference). When it is empty, `facet` transcribes the reference with the
  package's faster-whisper model; a reference with no recognisable speech
  fails before any POST. A clone piece whose profile row carries an empty
  `ref_text` is refused: recreate that profile with `voicestudio.profile`.
- Leave `instruct` empty for a clone profile: it changes the cloned
  timbre. Use it only for designed voices.
- To record it, read a script of neutral, declarative sentences (the
  original `guion-grabacion.md` is not shipped with this package).
- If a WAV arrives in stereo with one channel digitally silent, keep the
  live one (`ffmpeg -af "pan=mono|c0=c1"`); the profile runner repairs this
  case and prints the repair.
- The recipe for making the profile from local samples lives in the package
  README (`voicestudio.profile`).

Approved pieces to follow, by shape: a narrator piece
(`voice = "narradora"`, `model = "omnivoice"`) and a clone piece
(`voice = <profile id>`, `model = "cosyvoice"`, clips with `name` and `text`
only — no `seed`, since `cosyvoice` ignores seeds in the pinned backend
`c2ef998`, runs one attempt per clip, and pronunciation is varied by editing
text or punctuation). No sample bytes and no
profile id enter this package.

### Correcting a clone clip

The same text gives the same take whatever is tried: to correct a word the clone mispronounces, change how it is written. The spelling that is written is what is spoken, so keep the correct spelling for anything shown on screen, such as subtitles.

| As written in the script | What to write for the clone | What the clone said before |
| --- | --- | --- |
| `nihilismo` | `niilismo` | `nijilismo` |
| `heurística` | `eurística` | `cauristica` |
| `muellemente` | `muelle mente` | `mullirmente` |
| `beatífica` | `bea-tífica` | — |

They show three rules: drop a silent `h` between vowels when the clone reads it as a `j`; split an adverb or compound in two words; hyphenate a syllable the clone swallows.

These spellings worked for one cloned voice: they are a starting point, not a rule for every voice.

## The `omnivoice` licence

The OmniVoice weights are **CC-BY-NC** and **commercial use is forbidden**.
Record the acceptance once before the first `omnivoice` piece:

```sh
facet license accept omnivoice
```

An `omnivoice` piece with no acceptance fails in the core with
`license_not_accepted` (exit 4) and that hint; a `voxcpm2` piece runs with
nothing accepted. The runner never re-checks the licence. Accepting makes
the person who runs facet responsible for complying with the terms.

The backend gates the same engine through its own Model Catalogue: after
the readiness wait the run forwards the recorded acceptance for
`k2-fsa/OmniVoice` and `eustlb/higgs-audio-v2-tokenizer` and stores the
catalogue receipts. `facet license accept omnivoice` covers both repos;
accepting `higgs-audio-v2-tokenizer` alone never unlocks the engine.

## Judging the result

The runner itself verifies: after synthesis it transcribes each clip with
two faster-whisper listeners, `small` then `medium` (each loaded once per
run — on the GPU in float16 when the free VRAM fits both plus a 1 GiB
margin, else on the CPU with int8, printing one
`VERIFY listeners on CPU: ...` line saying why:
`faster-whisper-small-verify`, ~0.5 GB, and
`faster-whisper-medium-verify`, ~1.5 GB), and measures the word error
rate against the text, the clip length, and dropouts. A word of the clip's
text missed by both listeners is suspect: each comparison folds the word
(accents off, sound-alike spellings equal) and aligns the text against what
that listener heard. A clip over `wer_max = 0.05`, outside
0.5x-2.0x of its expected duration, with a run of digital silence
(all-zero samples) longer than 200 ms between its first and last non-silent
sample, or with a suspect word prints `REGENERATE` and is rewritten with
`seed + 1` (three tries per clip, the last attempt kept) on
`voicestudio.speak`. On `voicestudio.clone`
(`cosyvoice`), `cosyvoice` ignores seeds in the pinned backend (`c2ef998`), so
the runner performs a single synthesis attempt per clip instead of retrying
(adjust the text or punctuation to vary pronunciation), and a suspect word
fails the run naming every one
(`suspect word «w» (word n): small heard «a», medium heard «b»`). Fix a
suspect word by changing how it is written (for a clone, see the
correcting table) or, once the person has heard it, accept it with the
piece-level `accepted-words` list. When any clip stays suspect, every clip
is still synthesized and judged: the clips that pass are delivered with
their records, each suspect clip keeps its last take beside them as
`<name>.suspect.wav` marked as not accepted, and the run fails with one
error naming every suspect clip plus a `DETAIL` JSON block with the
per-clip detail and the delivered clips' records. The run record reports
the final `seed` (`null` on `cosyvoice`), the
number of attempts, `properties.cached`, and `suspect_words`, so a clip that
kept its first seed passed on first hearing. `verify` reports the longest
interior digital-silence run as `digital_silence_run_ms` and reports a
failing duration, word error, dropout, or suspect word with `passed` false.

A word that a listener repairs because it knows it, such as «nihilismo»
said «nijilismo», passes this check, so a clip that passes is not proof of
a correct pronunciation and a person still listens to the words that matter.

The second listener adds the time of the medium model to each run.

Two `voicestudio.speak` inputs tune generation: `num-step` (1 to 128) sets
the diffusion steps, `guidance-scale` (above 0, up to 20) the guidance.
Raise `num-step` for quality, lower it for speed; raise `guidance-scale`
when the voice drifts from the text. Omitting either keeps the engine
default (`voxcpm2` 10 and 2.0, `omnivoice` 16 and 2.0). The clone engine
reads neither. Set `cache = false` on a `speak` or `clone` piece to bypass
the verified-clip cache. The length gate catches gross failures only — a
stuck loop, trailing noise, swallowed words — not pacing: a clone follows
its reference speaker, so judge rhythm by ear.

## Clip cache

Identical requests reuse a verified clip from
`<FACET_HOME|~/.facet>/data/voicestudio/clip-cache` (keyed by engine/model
version, voice, text, generation parameters and seed — `null` for `cosyvoice`) instead of
synthesizing again. Only clips that passed verification when made are
cached; each take is still transcribed, cached or not, and
`properties.cached` records the origin. A later `verify` skips an asset
whose passing verification for the same file content is already recorded
(`verify-cache.json` beside the cache) and reports it as already verified.
The cache is capped at 1 GiB per
package (oldest evicted first). Set `cache = false` on a `speak` or `clone`
piece to bypass it, or delete the cache directory by hand to clear it.

## Pitfalls

- **The first second can sound robotic.** OmniVoice (and voxcpm2) sometimes
  start sharp or robotic on the opening second. Listen to the clip; a
  re-render with another seed usually settles it. No measured flags exist
  for this — judge it by ear.
- **`/health` is not readiness.** The backend answers `/health` ok while it
  is still importing the engine in the background; a first request in that
  window fails with `omnivoice package missing: cannot import name …`. The
  runner waits for `/model/status` to say `ready` before the first clip.
- **One engine per piece.** The piece-level `model` is the only model field
  and an entry cannot override it — two voices belong in two files that
  interleave later in HyperFrames. Two engines also do not fit in 8 GB.
- **The backend is facet-managed.** `facet run` starts the managed server;
  its data lives in `<FACET_HOME>/data/voicestudio/` and survives update
  and remove. The first run that uses an engine installs it: about 8 GB for
  `voxcpm2`, about 13 GB for `cosyvoice` (`omnivoice` is in-process). The
  first step on a new machine is creating the voice profiles with
  `voicestudio.profile` from the person's own reference recordings.
- **The same `seed` does not repeat a clip.** The output varies a little
  between calls.
- **A dropout fails the clip.** A run of digital silence (all-zero samples)
  longer than 200 ms inside speech fails verification
  (`digital_silence_run_ms`) and is retried with `seed + 1`.
- **Cloned profiles live in the person's data dir** and are never bundled.
  A missing profile is created with `voicestudio.profile` from the person's
  own reference recordings; the doctor names the recipe.
- **Verification is always on.** There is no skip field in the piece format
  and no flag the runner would accept. A clip is heard back every time.

The guidance above draws on public sources listed in
[references/sources.md](references/sources.md).
