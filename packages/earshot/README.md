# earshot — deterministic offline SFX and foley

Described sound effects and foley cues with a seeded pure-Python synth
covering the [earshot](https://github.com/Leonxlnx/earshot.git) catalog
(`613c867`, **MIT**). One capability, `earshot.sfx`, writing 48 kHz mono
WAVs. No model, no GPU, no network: about 2 GB of RAM and renders take
seconds.

## The code is the package

There is no `engine.server` and no model checkout: the runner synthesises
every cue itself with numpy (`_synth`) and normalises it with the
registry's `audiopreview` helpers. `facet pull earshot` installs the
pinned source beside the environment for reference; the runner never
imports it, so a broken checkout cannot break a render. `doctor` proves
the imports and a throwaway render instead of model files.

## Seed policy

Deterministic first: `run` builds one `numpy.random.default_rng` from
`[seed, sha256(description)]` and draws every random value (partial
phases, the noise bed) from that single stream in a fixed order. The same
seed with the same inputs renders a byte-identical WAV; a different seed
or a different description renders different bytes. `doctor` at `full`
depth renders the same cue twice and fails when the bytes differ.

## Offline mode

The synth makes no network calls. With `EARSHOT_OFFLINE=1` the runner
additionally replaces the socket constructors with a raising shim before
any verb runs, so a network call fails fast instead of hanging. Set it in
any sandboxed or metered run.

## Normalising

Every cue is normalised to its declared `target-lufs` (default **-23.0**,
the level for beds under voice; pass a louder target up to -10 for hits)
with `audiopreview.normalize`, which gains to the target and caps the
sample peak at **-1.0 dBFS**.

The asset records `post: "normalised"` with `lufs_before` (the synth
output before normalising) and `lufs_after` (the shipped cue); each is
JSON `null` when it is not measurable. `verify` still passes a cue within
**1.0 LUFS** of the target; a transient the ceiling holds below the
target warns `cue normalised to <measured:.2f> LUFS, target <target:.2f>
(peak-limited)` on `run` and fails `verify` with `peak_limited: true`.
A cue whose loudness cannot be measured (digital silence) warns `cue
loudness could not be measured (silence)`.
