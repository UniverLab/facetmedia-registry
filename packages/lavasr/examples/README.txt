Fixtures for the lavasr piece. No real person's voice is used.
- voice-low.wav: synthesized with the standard library only (no voice model):
  gated speech-like harmonic bursts at 8 kHz mono with a deterministic noise
  floor, 2.0 s, peak under 0 dBFS.
- restore.toml consumes voice-low.wav and writes voice-restored.wav (48 kHz)
  plus voice-restored.receipt.json.
