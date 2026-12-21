# earshot

User-facing notes for the `earshot` package (`earshot.sfx`), which renders
deterministic offline SFX and foley cues in pure Python and normalises
each cue to a target integrated loudness.

## Inputs

`earshot.sfx` accepts:

| Input | Type | Required | Bounds / default | Notes |
| --- | --- | --- | --- | --- |
| `description` | string | yes | — | English effect description; the family is read from its keywords |
| `seconds` | number | yes | `(0, 30]` | Cue length in seconds; the synth renders exactly this |
| `name` | string | yes | `^[a-z0-9][a-z0-9-]*$` | Asset base name; writes `<name>.wav` |
| `target-lufs` | number | no | `-23.0` (`-30` to `-10`) | Levelling target in LUFS; `-23.0` suits beds under voice, higher targets suit hits |
| `seed` | integer | no | `0` (`>= 0`) | Random seed; the same seed with the same inputs renders the same bytes |

## Seed policy and offline mode

The same seed with the same inputs renders a byte-identical WAV (48 kHz
mono PCM-16): the runner seeds one `numpy.random.default_rng` from
`[seed, sha256(description)]` and draws every random value from that
single stream in a fixed order. A different seed or description renders
different bytes.

The synth makes no network calls. With `EARSHOT_OFFLINE=1` the runner
replaces the socket constructors with a raising shim before rendering,
so any network call fails fast instead of hanging.

## Normalising and `verify`

`run` normalises the rendered cue to `target-lufs` with the registry's
`audiopreview` helper (gain to target, sample peak capped at `-1.0`
dBFS) and records `post: "normalised"` with `lufs_before` and
`lufs_after` (each JSON `null` when not measurable).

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
