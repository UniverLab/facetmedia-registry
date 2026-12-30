# acestep

Instrumental background beds from one English caption, with ACE-Step 1.5
turbo (MIT, commercial use allowed) rendered through ComfyUI's own ACE-Step
1.5 nodes. `facet run acestep.bed` composes a WAV of at most 30 s, retries
past interior silence and limits the peak to -1 dBFS, and `verify` checks
its duration, its peak and its interior silence. It belongs to the
**`audio`** facet and writes the `audio` kind, so its beds show through the
audio viewer.

One `.toml` is one track: the runner fills the `ace15` flow, submits it to
the ComfyUI server facet starts, downloads the render and writes
`<name>.wav` beside the piece, printing the duration and the peak. The
caption is the whole style control; the lyrics are always the fixed
six-part structure (`[Intro]`, `[Verse]`, `[Chorus]`, `[Bridge]`,
`[Chorus]`, `[Outro]`).

## Caption rules

The caption is English and decides the style. Without guidance the model
loads bass and kick with about 60 % of the energy under 120 Hz, so ask for
acoustic instruments and end with:

```
No drums, no percussion, no bass beat, no synthesizers
```

There is no separate instrumental switch in a piece: the flow always
encodes the fixed six-part lyrics, so singing never starts. The lab
discarded sung music forever, and the runner rejects a caption that names a
voice, vocal, vocalist, sing, singer, singing, sung, choir, lyrics, rap,
chant or speech with a plain error — facet reports it as `runner_failed`
(exit 1). `invalid_input` is a facet-side piece/schema error and never comes
out of this refusal.

## Piece fields

`acestep.bed` — instrumental bed from an English caption:

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `caption` | string | yes | English style caption; the runner refuses one asking for voice |
| `name` | string | yes | `[a-z0-9][a-z0-9-]*`, writes `<name>.wav` |
| `duration` | number | yes | seconds of music, at most 30 |
| `target-duration` | number | no | target length in seconds (above 30 and up to 300) to build a bed longer than 30 s from one 30 s render; requires `duration = 30` and `ffmpeg` on `PATH` |
| `seed` | integer | no (default 0) | random seed; a bed is reproducible from its seed; on interior silence the runner retries with `seed` + 1 (three retries) and records every seed tried in `seeds_tried` |
| `steps` | integer | no (default: the tier's) | denoising steps; a set value wins over the tier default |
| `guidance` | number | no (default: the tier's) | guidance scale, sent as the flow `cfg`; a set value wins over the tier default |
| `bpm` | integer | no | tempo, 30 to 300; unset keeps the flow default |
| `key` | string | no | musical key such as `C major`; unset keeps the flow default |
| `time-signature` | enum | no | metre, one of `2/4`, `3/4`, `4/4`, `6/8`; unset keeps the flow default |

`time-signature` is a closed set: `4/4` reaches the flow as its own
`timesig`, and the record's `params` keep the metre the piece wrote. Any
other value is refused as `invalid_input` before the runner or the server
starts.

For beds longer than 30 s, set `target-duration`:

- `target-duration` (seconds, above 30 and up to 300) builds a bed longer than
  30 s from one 30 s render, by chaining its musical body with 1 s crossfades
  and a 1.2 s fade out.
- `duration` must then be 30 (and `ffmpeg` must be on `PATH`).
- Verification fails when a silence of 0.5 s or more (below -50 dB) starts
  before the target minus 1.2 s.
- Known limit: the body is cut only at silence, so a decaying ACE-Step outro
  that stays above -50 dB can repeat mid-bed.

## Timings and verification

**14 to 44 s per 30 s track** on the reference GPU. `run` submits the filled
`ace15` flow to ComfyUI, downloads the rendered WAV, limits it so its peak
lands on **-1 dBFS** (quieter audio is never amplified) and measures it with
`ffmpeg` `silencedetect` at -45 dB with a 2 s minimum: a silence ending at
the end of the file is trailing and ignored, any other silence is interior.
On interior silence the run retries with `seed` + 1, up to three retries, and
keeps the first attempt without interior silence. If all four attempts have
it, the last audio is kept, the run warns `every attempt had
interior silence (seeds [...])`, and verification fails it with
`interior_silence_s`, so the run exits 3. The record carries `duration_s`,
`sample_rate_hz`, `lufs` and `peak_dbfs`, and its `params` carry
`seeds_tried` (every seed attempted, in order) and `seed` (the one kept).

`verify` passes a bed when its duration is within **1.0 s** of `duration` (or
`target-duration` when set), its peak sits above **-40 dBFS** (silence never
passes) and no interior silence survives, reporting the silence under
`interior_silence_s` with `verifier = "audiopreview"`. When
`target-duration` is set, `verify` also runs `ffmpeg` `silencedetect` and
fails when a silence of 0.5 s or more starts before `target-duration` minus
1.2 s. The preview (`<name>.wav.preview.json`) carries the waveform, the
integrated and momentary loudness with `target_lufs = null`, the silences
and the clipped samples.

## Loudness under voice

The bed is mixed into the landed narrado assembly. That is HyperFrames'
`narrado` contract, not a separate number: the voice files go through ffmpeg
`normalize` with `target-lufs = -16.0` and `true-peak-db = -1.5`, then ffmpeg
`mix` lays the voice layers (`role = "voice"`, `gain-db = 0.0`) over the bed
(`role = "bed"`) with `ducking = true`, `duck-db = -12.0` and `target-lufs =
-16.0`. The bed's own -1 dBFS peak is the level the mix starts from; the ducking
does the rest.

## Approved tracks and the sung-music verdict

The lab's approved beds are `baroque-allegro.wav` (Vivaldi-style allegro, 30 s)
and `romantic-nocturne.wav` (solo piano and string quartet, 30 s): both
acoustic, no percussion, and 2.5-16 % of their energy below 120 Hz. Both ship
as pieces in `examples/`, each with its WAV.

**Sung music is rejected forever.** The lab's verdict stands: this package
composes instrumental beds only, and a caption asking for voice fails before
the server is touched.

## Machine and doctor

`[requirements]`: **GPU** (`nvidia` or `amd`), **8 GB VRAM**, **16 GB
RAM**, **24 GB disk**, `exclusive = true` (one heavy job at a time) on
`linux`. The four checkpoints are facet-owned model files, pinned by URL,
sha256 and byte count, and linked into the ComfyUI checkout's `models/`
before the run.

`facet doctor acestep` runs `gpu`, `gpu_free`, `models`, `licenses`,
`checkout` (the pinned ComfyUI `main.py`) and `tier` at `quick` depth, plus
`server` (`/system_stats`) at `full`. The `models` check fails a checkpoint
with the wrong byte count and names `facet pull acestep` as its fix.

## Licences

The tool is ACE-Step 1.5 (**MIT**), commercial use allowed. The runner's own
dependencies include PyTorch (**BSD-3-Clause**) and soundfile
(**BSD-3-Clause**). All four manifest models are facet-owned and MIT; the
ComfyUI server is **GPL-3.0-or-later**.

## Example

`examples/baroque-allegro.toml`:

```toml
[inputs]
caption = "Lively, joyful Baroque chamber orchestra piece in the style of a Vivaldi allegro. Bright strings playing fast staccato and spiccato runs, harpsichord continuo, playful solo violin and flute melodies. Energetic, festive and elegant. Acoustic instruments only. No drums, no percussion, no bass beat, no synthesizers, no electronic sounds."
name = "baroque-allegro"
duration = 30
```

Run it with `scripts/try-package.sh acestep acestep.bed
packages/acestep/examples/baroque-allegro.toml`.

## Bundled examples

`facet example <capability> --run` copies the capability's example, with
every file it names, into a fresh folder and runs it there:

- `acestep.bed` — `examples/baroque-allegro.toml`, `examples/romantic-nocturne.toml`: `facet example acestep.bed --run`
