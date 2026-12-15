# ffmpeg

Normalise, mix, clean and convert audio clips with FFmpeg: `facet run
ffmpeg.normalize` brings clips to a loudness target with a two-pass EBU
R128 normalisation, `facet run ffmpeg.clean` cleans a recorded voice take
(picks the live channel when a mono mic landed on one side, denoises and
normalises it), `facet run ffmpeg.mix` lays voice layers over a music
or ambience bed with the bed ducked under the voice, `facet run
ffmpeg.convert` cuts, resamples and encodes to another format, and
`facet run ffmpeg.fx` adds a room reverb (small or medium) or an accent echo marking a quote to a whole clip
or to one time window of it. It belongs
to the **`audio`** facet and writes the `audio` kind, so its assets show
through the audio viewer. It runs the static FFmpeg binary bundled inside
the `imageio-ffmpeg` wheel — never a system ffmpeg — and measures every
result with soundfile and pyloudnorm (the binary ships no ffprobe). The
signal measurements live in the registry's `lib/audiopreview.py`, copied into
the environment as `facet_lib.audiopreview` (`uses = ["audiopreview"]` in the
manifest). Light package: **no models, no GPU, not exclusive**.

## Piece fields

The fields below are what `facet describe ffmpeg.<capability> --json`
reports for this manifest.

`ffmpeg.normalize` — bring clips to a loudness target (EBU R128,
two-pass) without clipping:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `clip` | array | yes | — | at least one clip: `name`, `audio` |
| `target-lufs` | number | no | −16.0 | −30 to −10, integrated loudness target |
| `true-peak-db` | number | no | −1.5 | −6 to 0, the peak ceiling in dBFS |
| `sample-rate-hz` | enum | no | `"48000"` | `"24000"`, `"44100"` or `"48000"` |

`ffmpeg.clean` — clean a recorded voice clip: extract one channel when
mono-on-one-side, reduce noise, and normalise loudness:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `audio` | path | yes | — | source audio or video the bundled FFmpeg decodes |
| `name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; writes `<name>.wav` |
| `channel` | enum | no | `auto` | `auto`, `mix`, `left`, `right` |
| `channels` | enum | no | `"1"` | `"1"` centered mono, `"2"` centered dual-mono stereo |
| `denoise` | boolean | no | `true` | `afftdn=nf=-25` spectral denoise |
| `highpass-hz` | integer | no | 80 | 0 to 300; `0` disables the high-pass |
| `target-lufs` | number | no | −16.0 | −30 to −10, integrated loudness target |
| `true-peak-db` | number | no | −1.5 | −6 to 0, the peak ceiling in dBFS |
| `sample-rate-hz` | enum | no | `"48000"` | `"24000"`, `"44100"` or `"48000"` |

`ffmpeg.mix` — lay voice layers over a music or ambience bed, with the
bed ducked under the voice:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; writes `<name>.wav` |
| `layer` | array | yes | — | at least one layer: `audio`, `role`, optional `gain-db`, `start-s`, and `highpass-hz` (`bed` only, 20 to 200 Hz, e.g. `60` for MOSS sound effects) |
| `ducking` | boolean | no | `true` | duck the beds under the voices |
| `duck-db` | number | no | −12.0 | −30 to 0, how far the beds drop |
| `target-lufs` | number | no | — | normalise the finished mix when given |

`ffmpeg.convert` — convert, resample or cut a clip:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `audio` | path | yes | — | any format the bundled FFmpeg decodes |
| `name` | string | yes | — | `[a-z0-9][a-z0-9-]*`; writes `<name>.<ext>` |
| `format` | enum | no | `wav` | `wav`, `flac`, `mp3`, `ogg` |
| `sample-rate-hz` | integer | no | — | 8000 to 96000; the source's when omitted |
| `channels` | enum | no | — | `"1"` or `"2"`; the source's when omitted |
| `start-s` / `end-s` | number | no | — | cut: keep from / up to this second |
| `snap-words` | path | no | — | a `whisper.transcribe` sidecar; the cut times move to word boundaries |
| `snap-margin-s` | number | no | 0.08 | 0 to 0.5; the margin kept around each snapped word |
| `bitrate-kbps` | integer | no | 128 | 32 to 320, lossy formats only |

`ffmpeg.fx` — a room reverb by convolution, over a whole clip or a window:

| Field | Type | Required | Default | Notes |
|-------|------|----------|---------|-------|
| `room` | enum | yes | — | `small` (0.25 s reverberation, 5 ms pre-delay), `medium` (0.55 s, 15 ms), or `accent` (four echoes at 45, 80, 125 and 190 ms with gains 0.235, 0.165, 0.106 and 0.059, marking a quote) |
| `wet` | number | no | 0.3 for `small`/`medium`, 1.0 for `accent` | 0.05 to 1.0, the level of the reverberated copy against the dry signal |
| `clip` | array | yes | — | at least one item; each writes `<name>.wav` |
| `clip[].name` | string | yes | — | `[a-z0-9][a-z0-9-]*` |
| `clip[].audio` | path | yes | — | any format the bundled FFmpeg decodes |
| `clip[].start-s` / `end-s` | number | no | — | a window: given together or not at all; without them the whole clip |

The impulse responses are generated by the package, not downloaded: a
seeded, exponentially decaying noise at the clip's sample rate for `small`
and `medium`, so the same room and rate always give the same samples; `accent`
is four unit impulses at 45, 80, 125 and 190 ms with gains 0.235, 0.165,
0.106 and 0.059. They carry no third-party licence.
The output keeps the clip's rate and channels, and lasts the clip plus a
0.35 s tail so the reverb is not cut at the end. With a window only the span
between `start-s` and `end-s` is reverberated, faded in and out over 30 ms at
its edges, placed back at `start-s`, and its tail rings on past `end-s` (at
most 190 ms for `accent`); the
audio before the window is left as it was. If the result would peak above
−1 dBFS, the whole output is lowered so that it peaks at −1 dBFS.
Use `small` or `medium` for a sense of space under the voice (`wet` defaults
to 0.3, where the rooms sit well below the dry signal); use `accent` with its
default `wet` of 1.0 to mark a quote with audible echoes.
Verification checks the duration (clip plus tail), that the loudness sits
between the clip's loudness minus 1 LU and plus 3 LU, that the sample peak is
at or under −1 dBFS and, with a window, that the audio before it is unchanged.

## How it runs

Every ffmpeg call is a subprocess in its own process group with
`-nostdin -hide_banner -y`; a non-zero exit reports its stderr tail as
the runner error. `normalize` is pure two-pass linear `loudnorm`: pass 1
runs `loudnorm … print_format=json` over the untouched source and parses
the measured values, pass 2 applies them with `linear=true`, resampled to
`sample-rate-hz`, and an `alimiter` lookahead peak limiter (5 ms attack,
50 ms release) at the true-peak ceiling (loudnorm's own estimate lets
about a quarter of a dB through when its 192 kHz stream is decimated, and
the verification measures the decoded file). When the gain the target
needs would push the projected true peak over the ceiling, the runner
falls back to bounded trimming: a plain `volume` gain plus the same
limiter, re-measured and corrected over up to four attempts. `mix` is one filtergraph: every
layer is converted to 48 kHz stereo (`aformat`), optionally high-passed
(`highpass` on `bed` layers when `highpass-hz` is set — e.g. `60` for
MOSS sound effects — to cut sub-bass before it eats `alimiter` headroom),
delayed (`adelay`) and scaled (`volume`), the voices are summed
(`amix`, `normalize=0`), the beds are compressed with `sidechaincompress`
keyed on the padded voice sum so they drop by about `duck-db` while the
voice sounds, and the result passes `alimiter` at −1 dBFS. A piece with
only beds is legal too: the beds are simply summed and limited, with
nothing to duck under. `clean` first decodes the source and, with
`channel = "auto"`, measures the left and right RMS: 1-channel mono (and
more than two channels) goes to `mix`, a 2-channel file whose sides differ
by 18 dB or more goes to `left` or `right`, anything else to `mix`. The
chosen channel is taken with `pan=mono|c0=c0` (left), `pan=mono|c0=c1`
(right) or `aformat=channel_layouts=mono` (`mix`, which downmixes stereo
cleanly and leaves mono at unity gain), then a `highpass` and
`afftdn=nf=-25` run, the result lands as a 32-bit float WAV and the same
loudness chain as `normalize` writes `<name>.wav` with `-ac` at `channels`.
`convert` cuts
with `-ss`/`-to` and encodes with the format's own encoder
(`pcm_s16le`, `flac`, `libmp3lame`, `libopus`). With `snap-words` naming a
`whisper.transcribe` sidecar, each cut time first moves to the nearest word
boundary plus `snap-margin-s` (0.08 s by default): a start inside a word goes
back to `word.start - margin`, an end inside a word goes forward to
`word.end + margin`, and a time in a silence longer than the margin keeps its
value. The record keeps the requested `start-s`/`end-s` beside the
`applied-start-s`/`applied-end-s` the run wrote, and the preview shows both.

## Verification and doctor

`verify` re-measures each asset by decoding it to 32-bit float WAV with
the bundled binary and measuring with soundfile and pyloudnorm:

- `normalize`: integrated loudness within `lufs_tol = 1.0` LU of
  `target-lufs`, peak at or below `true-peak-db` + 0.1 dB, duration
  within 20 ms of the source's;
- `clean`: the same loudness, peak and duration rules as `normalize`, plus
  the requested `channels` and `sample-rate-hz` in the decoded output;
- `mix`: duration equals the longest `start-s` + layer length within
  50 ms, peak at or below −0.9 dBFS, and with `target-lufs` the loudness
  within 1.0 LU;
- `convert`: the decoded output has the requested sample rate and
  channels (ogg always decodes at 48 kHz, as libopus requires) and its
  duration is within 20 ms of `end-s − start-s` (or the source's).

Every verdict reports `lufs`, `peak_dbfs`, `duration_s` and
`duration_error_s` under `verifier = "ffmpeg 7.0.2-static loudnorm"`.

`facet doctor ffmpeg` runs the package's own checks:

- `binary` (quick): the bundled ffmpeg runs `-version`.
- `encoders` (quick): every encoder behind the `format` enum is listed
  (`pcm_s16le`, `flac`, `libmp3lame`, `libopus`).
- `imports` (quick): numpy, pyloudnorm and soundfile import, with versions.
- `roundtrip` (full): a 1 s 440 Hz sine generated with `lavfi` is
  normalised to −16 LUFS and must measure within 1 LU.

Every failing check names `facet pull ffmpeg` as its fix.

## Licences

The tool chain is imageio-ffmpeg (BSD-2-Clause), numpy (BSD-3-Clause),
pyloudnorm (MIT) and soundfile (BSD-3-Clause). The FFmpeg binary bundled
inside the imageio-ffmpeg wheel is **GPL-3.0-or-later**: its
`-version` configuration line carries `--enable-gpl` (it also enables
`--enable-version3` and static x264/x265/libopus/libmp3lame). It runs
isolated as a separate process of the runner — uv downloads the wheel
from PyPI, facet distributes nothing of it — and it does not license the
audio it processes; records list it, and `commercial_use` stays true. The
package has no models.

## Machine cost

`requirements` in the manifest: **no GPU**, **1 GB RAM**, **0.3 GB
disk** (the environment plus the 28 MB binary), `exclusive = false` on
`linux` — the examples run alongside other light work, but they are
short: each of the four examples runs in a few seconds.

## Examples

`examples/voice.flac` is the lab's reference voice clip (the same 16 kHz
mono FLAC whisper transcribes); `examples/bed.flac` is a 15 s pink
noise bed, low-passed at 800 Hz and laid at −30 dBFS, generated once
with the bundled ffmpeg (`anoisesrc`), 117 KB.

`examples/clean.toml` cleans the same voice clip with `channel = "auto"` and
the manifest defaults (mono, denoise on, high-pass at 80 Hz, −16 LUFS); run
it with `scripts/try-package.sh ffmpeg clean
packages/ffmpeg/examples/clean.toml`. This source is 1-channel mono, so the
auto rule keeps it at unity gain and reports `params.channel = "mix"` in the
record.

`examples/normalize.toml` brings the voice to −16 LUFS; run it with
`scripts/try-package.sh ffmpeg normalize
packages/ffmpeg/examples/normalize.toml`. The record:

```json
{"bytes": 1013646, "id": "sha256:1854684e5c6af4b42b16aca9be2605d94abae7b39bbcf57d179c75346d08fac6", "kind": "audio", "mime": "audio/wav", "name": "voice-at-16", "path": "voice-at-16.wav", "properties": {"channels": 1, "duration_s": 10.558, "lufs": -16.9, "peak_dbfs": -1.5, "sample_rate_hz": 48000}, "provenance": {"capability": "ffmpeg.normalize", "package": {"name": "ffmpeg", "version": "0.1.4"}, "seed": null, "tool": {"name": "ffmpeg", "version": "ffmpeg version 7.0.2-static https://johnvansickle.com/ffmpeg/  Copyright (c) 2000-2024 the FFmpeg developers"}}, "record": 1, "verification": {"metrics": {"duration_error_s": 0.0, "duration_s": 10.558, "lufs": -16.9, "peak_dbfs": -1.5}, "status": "passed", "thresholds": {"lufs_tol": 1.0}, "verifier": "ffmpeg 7.0.2-static loudnorm"}}
```

The loudness stopped at −16.9 rather than −16.0 because this clip's peak
already sits high: the true-peak ceiling engaged, which is the other half
of "without clipping".

`examples/mix.toml` lays the voice over the bed, the voice starting at
2 s, ducking on, `target-lufs = -16`:

```json
{"bytes": 2880078, "id": "sha256:8635d2de048be74cd1b88183ce8cf97df7181dd0155a921cd48f4c2a60cf698a", "kind": "audio", "mime": "audio/wav", "name": "voice-over-bed", "path": "voice-over-bed.wav", "properties": {"channels": 2, "duration_s": 15.0, "lufs": -16.21, "peak_dbfs": -1.5, "sample_rate_hz": 48000}, "provenance": {"capability": "ffmpeg.mix", "package": {"name": "ffmpeg", "version": "0.1.4"}, "seed": null, "tool": {"name": "ffmpeg", "version": "ffmpeg version 7.0.2-static https://johnvansickle.com/ffmpeg/  Copyright (c) 2000-2024 the FFmpeg developers"}}, "record": 1, "verification": {"metrics": {"duration_error_s": 0.0, "duration_s": 15.0, "lufs": -16.21, "peak_dbfs": -1.5}, "status": "passed", "thresholds": {"lufs_tol": 1.0}, "verifier": "ffmpeg 7.0.2-static loudnorm"}}
```

The mix lasts 15.0 s — the bed's own length — even though the voice ends
near 12.6 s, because the padded sidechain key keeps holding the bed down
after the voice stops. Its preview summarises it as `mix · 15.0 s ·
-16.2 LUFS · peak -1.5 dBFS · bed ducked -12 dB`, and the momentary
curve shows the bed alone at about −40 LUFS for the first 2 s, the whole
mix at about −17 LUFS while the voice speaks, and the ducked bed alone
again at the tail; `facet preview voice-over-bed.wav` serves it in the
audio viewer.

`examples/convert.toml` cuts the first 5 s of the voice to Ogg Opus at
128 kbps:

```json
{"bytes": 85620, "id": "sha256:7b0198b6616a8cacdcf8e5857006203fdfcb06215e2fa98871ffd9ad7a93705e", "kind": "audio", "mime": "audio/ogg", "name": "voice-ogg", "path": "voice-ogg.ogg", "properties": {"channels": 1, "duration_s": 5.0, "lufs": -24.9, "peak_dbfs": -8.9, "sample_rate_hz": 48000}, "record": 1, "verification": {"metrics": {"duration_error_s": 0.0, "duration_s": 5.0, "lufs": -26.0, "peak_dbfs": -6.33}, "status": "passed", "thresholds": {}, "verifier": "ffmpeg 7.0.2-static loudnorm"}}
```

The ogg decodes at 48 kHz whatever the source was (libopus always runs
at 48 kHz), which is what `verify` expects for this format. All three
runs (24 October 2026, the lab machine) took a few seconds each, the
first pull included, and `facet doctor ffmpeg --json` reports
`healthy: true` after them.

## Bundled examples

`facet example <capability> --run` copies the capability's example, with
every file it names, into a fresh folder and runs it there:

- `ffmpeg.clean` — `examples/clean.toml`: `facet example ffmpeg.clean --run`
- `ffmpeg.convert` — `examples/convert.toml`: `facet example ffmpeg.convert --name convert --run`
- `ffmpeg.convert` snapped to words — `examples/convert-snap.toml`: `facet example ffmpeg.convert --name convert-snap --run`
- `ffmpeg.mix` — `examples/mix.toml`: `facet example ffmpeg.mix --run`
- `ffmpeg.normalize` — `examples/normalize.toml`: `facet example ffmpeg.normalize --run`
