# voicestudio

Narrates text through a [VoiceStudio](https://github.com/debpalash/VoiceStudio)
backend with the `narradora` clone, in Spanish, and verifies every clip by
transcribing it back with faster-whisper `small` — a clip that misses by
more than 5 % of its words is regenerated with another seed, always, with
no flag to turn it off.

Two engines speak that voice:

| `model` | Licence | Weights |
| --- | --- | --- |
| `voxcpm2` (default) | Apache-2.0 | the backend's |
| `omnivoice` | CC-BY-NC, no commercial use | the backend's, terms accepted once with `facet license accept omnivoice` |

`omnivoice` is the approved narrator engine: the `narradora` profile on the
`omnivoice` backend voice. A `voxcpm2` piece asks for nothing; an
`omnivoice` piece is gated per piece on its recorded acceptance.

A third engine, `cosyvoice` (Apache-2.0), speaks a person's own clone through
`voicestudio.clone`: see [Cloned voices](#cloned-voices-cosyvoice).

## The piece format

```toml
[inputs]
voice = "narradora"      # the cloned profile registered in the backend
model = "voxcpm2"        # omnivoice for the approved narrator engine
language = "es"          # the piece's language

[[inputs.clip]]
name = "intro"
text = "In this laboratory we test an English voice."
seed = 7
```

Each `voicestudio.speak` clip requires a `seed`; the verification loop retries
a failing clip with `seed + 1` (three tries per clip, the last attempt kept —
the record reports the final `seed` and the `attempts` count). `voicestudio.clone`
(`cosyvoice`) clips take `name` and `text` only (no `seed`). The entries carry
no `model` field: the piece-level `model` is the only model field anywhere in the
format, so a mixed-engine piece is not representable by construction.

## Pronunciation lexicon

Each voice owns a pronunciation file under `lexicon/` (`lexicon/narradora.toml`), mapping a word as written to its spoken spelling (`"LaTeX" = "latej"`). A piece opts words in with the `lexicon-words` input (on `speak` and `clone`); the runner rewrites each clip's text with the voice's entries before synthesis, longest match first on word boundaries. Words with no entry pass through intact; a declared word the file does not name fails as `invalid_input` before any synthesis.

## One engine per piece

One `.toml`, one engine. Two engines do not fit in 8 GB of VRAM, and two
voices belong in two files that interleave later in HyperFrames. The
manifest cannot say this twice — the entry list simply has no `model` key.
The piece-level `model` is the manifest model id the core gates on: an
`omnivoice` piece needs its acceptance, a `voxcpm2` one needs nothing.

## The backend is facet-managed

Facet pulls VoiceStudio at the pinned revision from its own `uv.lock`,
builds its server venv and starts it for each run: no clone, no start
command. Its data lives in `<FACET_HOME>/data/voicestudio/` (the backend's
`OMNIVOICE_DATA_DIR`) and survives update and remove.

The first run that uses an engine installs it through the backend's own
loopback API: about 8 GB for `voxcpm2`, about 13 GB for `cosyvoice`.
`cosyvoice` compiles pyworld from source on install, so it needs a C++
compiler (`sudo apt install build-essential`); the server runs with
`CC=gcc` and `CXX=g++` because facet's managed Python names clang, and the
doctor and the run refuse the install up front when `g++` is missing.
`omnivoice` is in-process and installs nothing. The backend keeps a used
engine loaded for 30 minutes after the last take
(`OMNIVOICE_SIDECAR_IDLE_TIMEOUT_S=1800`), so the takes of one batch — and
the verification after them — reuse the loaded engine instead of loading it
again; its GPU memory stays held that long. The first step on a new
machine is creating the voice profiles with `voicestudio.profile` from the
person's own reference recordings (see
[Making a profile](#making-a-profile-voicestudioprofile)).

`facet doctor voicestudio --json` also runs the machine checks itself: an
NVIDIA GPU, its VRAM readable, and no model but the backend's holding GPU
memory (one at a time). With `--full` it also probes the backend status,
the default voice profile and each sidecar engine's install state.

A run against a backend that is not answering fails naming the managed
server, so a missing backend is one line of output, not a stack trace.

## Base URL

The runner resolves the backend URL in this order:

1. `$FACET_SERVER_URL` — the managed server facet starts for each run;
2. `$VOICESTUDIO_URL` — the person's own choice (the default port
   is 3900);
3. `http://127.0.0.1:3900` — the managed server's default port.

The environment `facet run` hands the runner includes the person's own
variables untouched, so `VOICESTUDIO_URL` works without extra config.

## The `omnivoice` licence (CC-BY-NC)

The OmniVoice weights are **CC-BY-NC**: the upstream card states
"the pre-trained model is licensed under the CC-BY-NC", and the licensor
states no version. Commercial use is not allowed. The manifest records the
spdx exactly as `CC-BY-NC`, because the core matches an acceptance record
by that exact string.

The backend owns those weights, so the model entry in `package.toml` is
`backend = true` and `facet pull` skips it (`backend-owned, skipped`).
Before the first `omnivoice` piece, record the acceptance once:

```sh
facet license accept omnivoice
```

`facet run` then gates per piece: a piece whose `model` is `omnivoice` with
no recorded acceptance fails with `license_not_accepted` (exit 4) and the
hint above; a `voxcpm2` piece runs with nothing accepted. The runner never
re-implements that check. Accepting makes the person who runs facet
responsible for complying with the terms.

The managed backend keeps its own Model Catalogue gate for the same engine:
after the readiness wait and before any narration, the run forwards the
recorded facet acceptance to the backend for two repos — `k2-fsa/OmniVoice`
and `eustlb/higgs-audio-v2-tokenizer` — and stores the catalogue receipts
beside the facet record. Accepting `omnivoice` covers both repos; accepting
the `higgs-audio-v2-tokenizer` model id alone never unlocks the engine. A
piece that reaches the backend with no recorded `omnivoice` acceptance fails
with `license_not_accepted` (exit 4) naming both repos and the accept
command, and changed backend terms fail the same way until re-accepted. A
remote backend (anything but loopback) is only ever read: it must already
report both repos accepted in its own catalogue.

## Cloned voices (cosyvoice)

`voicestudio.clone` speaks a person's own clone on the `cosyvoice` engine
(Apache-2.0, about 15 s per clip). It is the engine closest to the owner's
rhythm in the lab comparison: about 5 % faster than the real voice, against
14 % for `omnivoice` and 19 % for `voxcpm2`, with a pitch band of
135–144 Hz against the real 136–140 Hz. With the narrator it sounded
somewhat Spanish-from-Spain, so the clone is the second voice at most,
never the lead.

```toml
[inputs]
voice = "d4e9ee57"       # the local profile id; profiles are never bundled
model = "cosyvoice"      # the clone engine, the only one this piece may name
language = "es"

[[inputs.clip]]
name = "mi-voz"
text = "In this laboratory we test an English voice."
```

In the pinned VoiceStudio backend (`c2ef998`), `cosyvoice` ignores seeds, so
`voicestudio.clone` takes no `seed` (passing `seed` is refused), performs a
single synthesis attempt per clip, and records `seed = null`. To vary
pronunciation on a clone clip, adjust the text or punctuation instead.

The voice is a local-only profile id, not a name from a fixed list. The
runner asks the backend for its profiles and refuses an id that is not
installed here. Profiles are created by the `voicestudio.profile` capability
from the person's local samples and are never vendored: see
[Making a profile](#making-a-profile-voicestudioprofile). The approved
pattern is the clone piece above (`voice = <profile id>`,
`model = "cosyvoice"`).

Two voices are two pieces: the narrator in one file (`narradora` on
`omnivoice`) and the person in another (`voice = <profile id>` on
`cosyvoice`), interleaved later in HyperFrames. One `.toml` carries one
engine only; a two-engine piece fails `invalid_input` before synthesis, and
the runner refuses a clone piece naming any engine but `cosyvoice`.

Clone only with the owner's permission (`AGENTS.md:259`). The runner never uploads
a sample anywhere: it sends text to the local backend and reads the WAV back.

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

## Making a profile (`voicestudio.profile`)

**Ask the owner first, always.** A cloned voice is that person's voice: only
make a profile from samples they gave you for it, and only with their
permission (`AGENTS.md:259`).

`voicestudio.profile` turns a local reference recording into a clone profile
the backend keeps on this machine. The sample never enters the registry and
no profile is ever vendored.

```toml
[inputs]
name = "mi-voz"
ref-audio = "samples/mi-voice.wav"   # relative to this piece file
ref-text = "The exact words spoken in the recording."  # optional: transcribed when empty
language = "es"
```

```sh
facet run voicestudio.profile mi-voz.toml
```

The reference is 7–30 s of neutral speech, read from a recording script.
A questioning or exclamatory start
contaminates the clone with a sharp attack and skips the first sentences, so
the runner refuses a take outside that window instead of posting it. It also
repairs the laptop stereo case: when one channel is digitally silent and the
other carries the voice, it keeps the live channel (what
`ffmpeg -af pan=mono|c0=c1` does manually) and prints the repair. Finally it
takes the reference to −20 LUFS, as the approved reference was, with the
sample peak capped at −1 dBFS.

`ref-audio` is a `path` input resolved relative to the piece file. The runner
validates the take, then POSTs it once as the backend's `ref_audio` multipart
field with `kind=clone`, `name`, `language`, `instruct` (leave empty for a
clone — `instruct` changes the cloned timbre and applies to designed voices
only) and `ref_text`: the
`ref-text` input trimmed, or, when it is empty, the reference transcribed by
the runner with the package's faster-whisper model in the profile's language.
A reference whose transcript is empty after trimming fails the run before any
POST (`no recognisable speech`). A `voicestudio.clone` piece whose profile row
carries an empty `ref_text` is refused before synthesis: recreate that profile
with `voicestudio.profile`. An empty name is refused before any POST, and a
backend 4xx/5xx fails the run.

The backend persists the audio under its own app-data `VOICES_DIR`; the run
writes only `<name>.profile.json` beside the piece, a receipt with the
returned profile `id`, `name` and `language` plus the posted `ref_text` and
whether it was `given` or `transcribed` (printed as `REF_TEXT <name>`).
Nothing else is written, and no sample or profile enters the registry.
`facet run` verifies by default: the receipt passes while its id is still in
the backend's `GET /profiles` listing. `voicestudio.profile` is the one
capability that declares `verify_uses_server = true`, so `facet check
<name>.profile.json` starts the managed backend to re-read that listing; the
other capabilities verify without it. `facet preview` writes
`<name>.profile.json.preview.json` for the `generic` viewer (the receipt's id,
name and language).

## Ready versus health

`/health` answers `ok` while the backend's background import is still
running, so a first request races it and can fail with `omnivoice package
missing`. The runner therefore never trusts `/health` alone: connect, then
poll `GET /model/status` until

- `ready` — an engine is preloaded; synthesis starts at once;
- `idle` that **stays** idle for 30 s — nothing preloaded: the **first**
  synthesis call loads the engine, so the request carries the lab's long
  timeout (900 s). An idle that turns into `loading` is a preload already
  on its way, and the runner waits for it rather than racing it;
- `error` — the run fails, naming the state and the error the backend
  reported (a failed load travels in the payload's `error` field while
  `status` stays `idle` or `loading`).

## The verification loop

The package embeds two faster-whisper listeners (both MIT-licensed, fetched
once by `facet pull voicestudio`): `small` (id
`faster-whisper-small-verify`, ~0.5 GB) and `medium` (id
`faster-whisper-medium-verify`, ~1.5 GB). The `omnivoice` entry is
backend-owned, carries no bytes and no source, and the doctor reports it as
`backend-owned: omnivoice` instead of checking a byte size. After each
synthesis the runner transcribes the
clip back with both listeners (small first, then medium, each loaded once per
run: on the GPU in float16 when the free VRAM fits both listeners plus a
1 GiB margin, else on the CPU with int8 — the fallback prints one
`VERIFY listeners on CPU: ...` line saying why), folds tildes
(NFKD: `hipótesis` →
`hipotesis`) and spells
numbers below a million in words (Whisper writes `2026` where the text
says `dos mil veintiséis`), then compares word sequences and checks the
clip's duration and silence. A word of the clip's text missed by both
listeners is suspect: each listener's comparison folds the word further
(accents off, sound-alike spellings equal, so `muelle mente` heard as
`muellemente` is no miss) and aligns the text against what it heard. Over
5 % of words wrong, outside 0.5x-2.0x of
its expected duration, or holding a run of digital silence (all-zero
samples) longer than 200 ms between its first and last non-silent sample,
or with a suspect word →
on `voicestudio.speak`, `REGENERATE` is printed and `seed + 1` is tried, at most
three attempts per clip; on `voicestudio.clone` (`cosyvoice`), the pinned
backend ignores seeds, so synthesis performs a single attempt per clip without
retrying (adjust the text or punctuation to vary pronunciation). A clip with
a suspect word is regenerated with `seed + 1` like any failed clip on
`speak`; on `clone` the run fails naming every suspect word
(`suspect word «w» (word n): small heard «a», medium heard «b»`), and the
receipt metrics carry them as `suspect_words` (empty when there are none).
When any clip stays suspect, every clip is still synthesized and judged:
the clips that pass are delivered with their records, and each suspect clip
keeps its last take beside them as `<name>.suspect.wav`, marked as not
accepted. The run then fails with one error naming every suspect clip, each
suspect word and what each listener heard, and the path of each kept take,
plus a `DETAIL` JSON block with the per-clip detail and the delivered clips'
records. A suspect word is fixed by changing how it is written (for a clone, see
[Correcting a clone clip](#correcting-a-clone-clip)) or, once the person
has heard it, accepted with the piece-level `accepted-words` list.
A clip still failing after those attempts is not dropped: the runner keeps
the last attempt's WAV, seed (`null` for `cosyvoice`) and transcript, and the
`verify` verb reports
that asset with `passed: false`, its metrics (including
`digital_silence_run_ms` and `suspect_words`) and the thresholds. The core
turns that verdict into the record's failed verification status and
`facet run` exits 3 (`verification_failed`).

A word that a listener repairs because it knows it, such as «nihilismo»
said «nijilismo», passes this check, so a clip that passes is not proof of
a correct pronunciation and a person still listens to the words that matter.

The second listener adds the time of the medium model to each run.

`verify` skips an asset whose stored record already holds a passing
verification made by the same listener for the same file content: it reports
the asset as already verified with the stored numbers
(`already_verified: true`) and transcribes only the rest. The records live in
`<FACET_HOME>/data/voicestudio/verify-cache.json`, keyed by the file's
sha256; a changed file re-transcribes.

There is no piece-level skip: the piece inputs stay voice, model, language,
clip, generation parameters and cache. The only opt-out is the core's
`facet run --no-verify` flag, which skips the verify verb; it never skips
this run-time loop.

## Clip cache

`voicestudio.speak` and `voicestudio.clone` keep verified clips under
`<FACET_HOME|~/.facet>/data/voicestudio/clip-cache`, keyed by the engine and
model version, the voice or reference profile, the exact text and every
audio parameter (including the attempt seed on `voicestudio.speak`; `voicestudio.clone`
uses `null`). An identical request reuses the
cached clip instead of synthesizing it, but each take is still transcribed,
cached or not. Only a clip that passed verification when it was made
is stored, and the record marks each clip's origin in `properties.cached`.
A later `verify` skips an asset whose passing verification for the same
file content is already recorded (see the verification loop) instead of
transcribing it again.

The cache is capped at 1 GiB per package (oldest evicted first). Set
`cache = false` on a `speak` or `clone` piece to bypass it. Delete the cache
directory by hand to clear it; `facet clean` does not sweep it.

## Preview

Each clip lands beside the piece file as `<name>.wav`, previewed by facet's
`audio` viewer: the preview JSON (waveform, duration, loudness, silences and
the speech check with its word alignment) is what an agent reads, and the
viewer draws the inline player with the waveform and the momentary loudness
for the person. The backend renders as it likes, so `loudness.target_lufs`
is `null`: nothing in this package normalises the clip. The approved
reference narration is the `narradora` voice, verified word for word against
its text.

## Doctor

`facet doctor voicestudio --json` first checks the machine: an NVIDIA GPU
(the manifest declares `gpu = true`), its VRAM (total and free, per GPU),
and no other model loaded on it — a backend answering `ready` or `loading`
owns the GPU, an `idle` one has nothing loaded (the VRAM rows say what is
free), and when none answers, any compute process on the GPU fails the
check (`stop the other GPU job: one model at a time`).
Then the runner's imports and the embedded whisper model (missing files:
`facet pull voicestudio`).
With `--full` it also probes `GET /model/status`, the default voice
profile `narradora`, and each sidecar engine's install state. Profiles are
local to the person's data dir and are NEVER bundled with the package; a
missing `narradora` profile is created with
`facet run voicestudio.profile <piece>` with `name = "narradora"` — the
doctor's report names this recipe.

## Licences

The VoiceStudio backend is AGPL-3.0-only and runs on the person's machine
as their tool; the runner talks to it over HTTP and licenses nothing of it.
The verification model (faster-whisper, ctranslate2) is MIT, the `voxcpm2`
and `cosyvoice` engines are Apache-2.0, and the `omnivoice` engine's weights
are CC-BY-NC (non-commercial): see
[the licence section](#the-omnivoice-licence-cc-by-nc).

## Bundled examples

`facet example <capability> --run` copies the capability's example, with
every file it names, into a fresh folder and runs it there:

- `voicestudio.clone` — `examples/clone.toml`: `facet example voicestudio.clone --run`
- `voicestudio.profile` — `examples/profile.toml`: `facet example voicestudio.profile --run`
- `voicestudio.speak` — `examples/speak.toml`: `facet example voicestudio.speak --run`

Needs a running VoiceStudio backend; `clone` and `profile` also need the person's own voice material.
