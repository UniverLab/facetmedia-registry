Synthetic fixtures for the voicecorpus example. No real person's voice is used.
- recording.wav: 23 s synthetic mono 16 kHz WAV with two alternating tones
  standing in for two speakers, timed to match recording.json.
- recording.json: whisper-style sidecar with timed segments for the synthetic
  recording.
- speaker-ref.wav: 8 s synthetic mono 16 kHz WAV standing in for the target
  speaker's clean reference clip.
Replace all three with your own recording, its whisper transcript, and a clean
7-30 s reference clip of the person who agreed to the use of their voice.
