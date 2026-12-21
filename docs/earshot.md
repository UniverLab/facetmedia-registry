# earshot

User-facing notes for the `earshot` package (`earshot.sfx`), which renders
deterministic offline SFX and foley cues in pure Python (zero VRAM, no
GPU, no model download; pinned GitHub source `613c867`, **MIT**) and
normalises each cue to a target integrated loudness.

## Inputs

`earshot.sfx` accepts:

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `description` | string | yes | — | English effect description; the family is read from its keywords |
| `seconds` | number | yes | `(0, 30]` | Cue length in seconds; the synth renders exactly this |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Asset base name; writes `<name>.wav` |
| `target-lufs` | number | no | `-23.0` (`-30` to `-10`) | Levelling target in LUFS; `-23.0` suits beds under voice, higher targets suit hits |
| `seed` | integer | no | `0` (`>= 0`) | Random seed; the same seed with the same inputs renders the same bytes |

## Families

The runner picks the first matching family from `description`
(case-insensitive substring match) and records it in `properties.family`:

- `chime` — `bell`, `chime`, `tone`, `ring`, `alert`, `ding`
- `ambience` — `rain`, `wind`, `water`, `sea`, `fire`, `crowd`, `room`, `storm`
- `sweep` — `whoosh`, `sweep`, `riser`, `pass`, `fly`
- `impact` — `knock`, `door`, `thud`, `hit`, `slam`, `crash`, `boom`, `step`
- `click` — `click`, `switch`, `key`, `type`, `snap`, `latch`
- `texture` — fallback when no keyword matches

## Seed policy and offline mode

The same seed with the same inputs renders a byte-identical WAV (48 kHz
mono PCM-16): the runner seeds one `numpy.random.default_rng` from a
`SeedSequence` of `[seed, sha256(description.strip().lower())]` (first 8
bytes) and draws every random value from that single stream in a fixed
order. A different seed or a different normalised description renders
different bytes. `doctor` at `full` depth renders the same 1 s throwaway
cue twice and fails the `render` check if the bytes differ.

The synth makes no network calls. With `EARSHOT_OFFLINE=1` every verb
(`run`, `verify`, `preview`, `doctor`) replaces `socket.socket` and
`socket.create_connection` with a raising shim before running, so any
network call fails fast (`EARSHOT_OFFLINE=1: network calls are disabled`)
instead of hanging.

## Normalising and `verify`

`run` normalises the rendered cue to `target-lufs` with the registry's
`audiopreview` helper (gain to target, sample peak capped at `-1.0`
dBFS) and records `post: "normalised"` with `lufs_before`, `lufs_after`,
`lufs`, `peak_dbfs`, `peak_limited`, `duration_s`, `sample_rate_hz`
(`48000`), and `family` (`lufs`, `lufs_before`, and `lufs_after` are
JSON `null` when not measurable).

If the normalised cue is below target and held at the peak ceiling
(`lufs_after < target-lufs - 1.0` and `peak_dbfs >= -1.1`), `run` emits
`cue normalised to <measured:.2f> LUFS, target <target:.2f> (peak-limited)`
in the top-level `warnings` list. If the cue's loudness is digital
silence (not measurable), `run` warns
`cue loudness could not be measured (silence)`.

`verify` re-measures integrated loudness (`lufs`) and peak level
(`peak_dbfs`) on `<name>.wav` and passes a cue if and only if:

- `abs(lufs - target-lufs) <= 1.0` (`lufs_tol = 1.0` LU, inclusive).

A cue outside that tolerance fails verification even if the limiter held
its peak near the `-1.0 dBFS` cap (`lufs < target-lufs - 1.0` and
`peak_dbfs >= -1.1`).

For every verified WAV, `metrics` records `lufs`, `target_lufs`,
`peak_dbfs`, `duration_s`, and `peak_limited` (reported on both passing
and failing cues). When a cue fails loudness verification,
`metrics.reason` explains the mismatch with the measured LUFS, target,
and tolerance — and appends `(peak-limited at cap)` when `peak_limited`
is `true`, for example:

```text
-33.90 LUFS vs target -23.0 LUFS ±1.0 (peak-limited at cap)
```
