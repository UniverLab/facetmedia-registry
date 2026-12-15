"""Pure FFmpeg command building for the ffmpeg package: arguments, filtergraphs, parsing.

stdlib only, no imports from the package environment: the runner wires
these functions to the bundled static binary and to ``audiopreview``, and
``tests/test_ffmpeg_graph.py`` asserts the exact strings on fixed inputs.
Every number that reaches an argument goes through ``:g`` so a command
reads the same everywhere.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final

#: The encoder behind each ``format`` value of ``convert``; the enum is exactly
#: those whose encoder appears in the bundled build's ``-encoders``.
CODECS: Final[dict[str, str]] = {
    "wav": "pcm_s16le",
    "flac": "flac",
    "mp3": "libmp3lame",
    "ogg": "libopus",
}
#: Formats whose encoder spends bits; they take ``-b:a``.
LOSSY: Final[frozenset[str]] = frozenset({"mp3", "ogg"})
#: alimiter's ceiling: -1 dBFS in linear, so a mix peak stays at or below it.
LIMIT: Final[float] = 0.891251
#: loudnorm's second pass always fixes the loudness range at this.
LOUDNORM_LRA: Final[float] = 11.0
#: The lookahead peak limiter both normalize paths end with: a transparent
#: ceiling, fast enough to catch transients and slow enough to stay smooth.
LIMITER_ATTACK_MS: Final[float] = 5.0
LIMITER_RELEASE_MS: Final[float] = 50.0
#: One ``"key" : "value",`` line inside loudnorm's JSON report.
_JSON_LINE: Final[re.Pattern[str]] = re.compile(r'^\s*"([^"]+)"\s*:\s*"([^"]*)",?\s*$')
#: One ``ffmpeg -encoders`` listing line: six flag characters, then the name.
_ENCODER_LINE: Final[re.Pattern[str]] = re.compile(r"^\s*[A-Z.]{6}\s+(\S+)")


def num(value: float) -> str:
    """A number for an ffmpeg argument, in the shortest exact form."""
    return f"{value:g}"


def loudnorm_json(stderr: str) -> dict[str, float]:
    """The last ``{...}`` block of loudnorm's ``print_format=json`` report, floats only."""
    end = stderr.rfind("}")
    start = stderr.rfind("{", 0, end) if end != -1 else -1
    if end == -1 or start == -1:
        raise ValueError("loudnorm printed no JSON block in its stderr")
    measured: dict[str, float] = {}
    for line in stderr[start + 1 : end].splitlines():
        match = _JSON_LINE.match(line)
        if match is None:
            continue
        key, raw = match.groups()
        try:
            measured[key] = float(raw)
        except ValueError:
            continue  # normalization_type and friends stay out
    return measured


def measure_args(input: Path, output: Path) -> list[str]:
    """Decode any input to a 32-bit float WAV the measurements can read (no ffprobe)."""
    return ["-i", str(input), "-acodec", "pcm_f32le", "-f", "wav", str(output)]


def _limiter(true_peak_db: float) -> str:
    """The smooth lookahead ceiling every normalize output passes through."""
    limit = num(10 ** (true_peak_db / 20))
    return (
        f"alimiter=limit={limit}:attack={num(LIMITER_ATTACK_MS)}"
        f":release={num(LIMITER_RELEASE_MS)}:level=false"
    )


def normalize_args(
    input: Path,
    output: Path,
    target_lufs: float,
    true_peak_db: float,
    measured: Mapping[str, float],
    sample_rate_hz: int,
    channels: int | None = None,
) -> list[str]:
    """Pass 2: loudnorm with pass 1's measured values in linear mode, resampled,
    then the lookahead peak limiter, to a WAV.

    The trailing alimiter is the true-peak ceiling the verify rule measures:
    loudnorm's own estimate lets about a quarter of a dB through when its
    192 kHz stream is decimated to the output rate, and the spec keeps the
    decoded peak at or below ``true_peak_db`` + 0.1.
    """
    chain = (
        f"loudnorm=I={num(target_lufs)}:TP={num(true_peak_db)}:LRA={num(LOUDNORM_LRA)}"
        f":measured_I={num(measured['input_i'])}"
        f":measured_TP={num(measured['input_tp'])}"
        f":measured_LRA={num(measured['input_lra'])}"
        f":measured_thresh={num(measured['input_thresh'])}"
        f":offset={num(measured['target_offset'])}"
        ":linear=true:print_format=summary"
        f",aresample={int(sample_rate_hz)}"
        f",{_limiter(true_peak_db)}"
    )
    args = ["-i", str(input), "-af", chain]
    if channels is not None:
        args.extend(["-ac", num(channels)])
    args.append(str(output))
    return args


def limited_normalize_args(
    input: Path,
    output: Path,
    gain_db: float,
    true_peak_db: float,
    sample_rate_hz: int,
    channels: int | None = None,
) -> list[str]:
    """The bounded-trim fallback: a plain volume gain, resampled, limited.

    Used when linear loudnorm would push the projected true peak over the
    ceiling: the runner trims the gain in small steps until the measured
    loudness lands on target or the attempts run out.
    """
    chain = f"volume={num(gain_db)}dB,aresample={int(sample_rate_hz)},{_limiter(true_peak_db)}"
    args = ["-i", str(input), "-af", chain]
    if channels is not None:
        args.extend(["-ac", num(channels)])
    args.append(str(output))
    return args


#: The spectral denoise the clean capability applies by default: afftdn's noise floor.
CLEAN_DENOISE: Final[str] = "afftdn=nf=-25"
#: The channel selections the clean pre-stage understands, and their filter.
CLEAN_CHANNELS: Final[dict[str, str]] = {
    "left": "pan=mono|c0=c0",
    "right": "pan=mono|c0=c1",
    "mix": "aformat=channel_layouts=mono",
}


def clean_pre_chain(channel: str, *, denoise: bool = True, highpass_hz: int = 80) -> str:
    """The mono pre-cleanup chain: pick the channel, high-pass the rumble, denoise.

    ``mix`` is ``aformat=channel_layouts=mono`` rather than ``pan=mono|c0=0.5*c0+0.5*c1``:
    aformat downmixes stereo and multichannel cleanly and leaves a 1-channel
    mono at unity gain, where the pan would halve its amplitude by 6 dB.
    """
    try:
        steps = [CLEAN_CHANNELS[channel]]
    except KeyError:
        known = ", ".join(sorted(CLEAN_CHANNELS))
        raise ValueError(f"unknown channel {channel!r} (known: {known})") from None
    if highpass_hz > 0:
        steps.append(f"highpass=f={int(highpass_hz)}")
    if denoise:
        steps.append(CLEAN_DENOISE)
    return ",".join(steps)


def clean_pre_args(
    input: Path, output: Path, channel: str, *, denoise: bool = True, highpass_hz: int = 80
) -> list[str]:
    """The pre-cleanup call: the channel chain to a 32-bit float WAV loudnorm can read."""
    chain = clean_pre_chain(channel, denoise=denoise, highpass_hz=highpass_hz)
    return ["-i", str(input), "-vn", "-af", chain, "-acodec", "pcm_f32le", "-f", "wav", str(output)]


def measure_chain(target_lufs: float, true_peak_db: float) -> str:
    """Pass 1: loudnorm measures the input untouched and prints JSON on stderr."""
    return (
        f"loudnorm=I={num(target_lufs)}:TP={num(true_peak_db)}:LRA={num(LOUDNORM_LRA)}"
        ":print_format=json"
    )


def mix_filtergraph(layers: Sequence[Mapping[str, object]], ducking: bool, duck_db: float) -> str:
    """One filtergraph: layers delayed and scaled, voices summed, beds ducked, alimited.

    A piece without a voice is legal (a bed alone, or several beds), so
    the beds form the mix directly: an ``amix`` with no voice sum to key
    on would be ``amix=inputs=0``, which ffmpeg rejects.
    """
    steps = [_layer_step(index, layer) for index, layer in enumerate(layers)]
    voices = [index for index, layer in enumerate(layers) if str(layer["role"]) == "voice"]
    beds = [index for index, layer in enumerate(layers) if str(layer["role"]) != "voice"]
    if not voices:
        steps.append(_sum_step(beds, "mix"))
        steps.append(f"[mix]alimiter=limit={num(LIMIT)}[out]")
        return ";".join(steps)
    steps.append(_sum_step(voices, "vsum"))
    if not beds:
        steps.append(f"[vsum]alimiter=limit={num(LIMIT)}[out]")
        return ";".join(steps)
    steps.append(_sum_step(beds, "bsum"))
    if ducking:
        steps.extend(_duck_steps(duck_db))
    else:
        steps.append("[vsum][bsum]amix=inputs=2:normalize=0[mix]")
    steps.append(f"[mix]alimiter=limit={num(LIMIT)}[out]")
    return ";".join(steps)


#: Bounds on a mix bed layer's optional high-pass cutoff, in Hz.
MIX_HIGHPASS_MIN: Final[int] = 20
MIX_HIGHPASS_MAX: Final[int] = 200


def _layer_highpass(index: int, layer: Mapping[str, object]) -> str | None:
    """Optional high-pass filter for a bed layer; refused on non-bed layers or bad values."""
    hz = layer.get("highpass_hz")
    if hz is None:
        return None
    if (
        layer.get("role") != "bed"
        or isinstance(hz, bool)
        or not isinstance(hz, int)
        or not (MIX_HIGHPASS_MIN <= hz <= MIX_HIGHPASS_MAX)
    ):
        raise ValueError(
            f"layer {index}: highpass_hz must be an integer from "
            f"{MIX_HIGHPASS_MIN} to {MIX_HIGHPASS_MAX} for bed layers only"
        )
    return f"highpass=f={hz}"


def _layer_step(index: int, layer: Mapping[str, object]) -> str:
    """One layer: aformat to 48 kHz stereo, optional high-pass, delayed, scaled."""
    hp = _layer_highpass(index, layer)
    delay_ms = int(round(float(layer.get("start_s", 0.0)) * 1000))
    delay = f"{num(delay_ms)}|{num(delay_ms)}"
    gain = num(float(layer.get("gain_db", 0.0)))
    parts = [f"[{index}:a]aformat=sample_rates=48000:channel_layouts=stereo"]
    if hp is not None:
        parts.append(hp)
    parts.extend([f"adelay={delay}", f"volume={gain}dB[l{index}]"])
    return ",".join(parts)


def _sum_step(indices: Sequence[int], label: str) -> str:
    """Sum the given layer outputs; a single layer passes through with anull."""
    if len(indices) == 1:
        return f"[l{indices[0]}]anull[{label}]"
    inputs = "".join(f"[l{index}]" for index in indices)
    return f"{inputs}amix=inputs={len(indices)}:normalize=0[{label}]"


def _duck_steps(duck_db: float) -> list[str]:
    """The bed ducked under the voice: sidechaincompress keyed on the padded voice sum.

    The ``apad`` is mandatory: sidechaincompress stops when its key stops, so
    a padded key is what lets a short voice hold a long bed down to the end.
    """
    ratio = num(duck_ratio(duck_db))
    compressor = (
        "[bsum][vkeyp]sidechaincompress=threshold=0.001"
        f":ratio={ratio}:attack=20:release=300:makeup=1[bduck]"
    )
    return [
        "[vsum]asplit=2[vout][vkey]",
        "[vkey]apad[vkeyp]",
        compressor,
        "[vout][bduck]amix=inputs=2:normalize=0[mix]",
    ]


def duck_ratio(duck_db: float) -> float:
    """The sidechain ratio whose compression drop is about ``duck_db`` when keyed."""
    return 1.0 / (1.0 - abs(duck_db) / 44.0)


def mix_args(filtergraph: str, inputs: Sequence[Path], output: Path) -> list[str]:
    """The mix call: one ``-i`` per layer in piece order, the graph, ``[out]`` mapped."""
    args: list[str] = []
    for path in inputs:
        args.extend(["-i", str(path)])
    args.extend(["-filter_complex", filtergraph, "-map", "[out]", str(output)])
    return args


def convert_args(
    input: Path,
    output: Path,
    fmt: str,
    cut: tuple[float | None, float | None] = (None, None),
    sample_rate_hz: int | None = None,
    channels: int | None = None,
    bitrate_kbps: int = 128,
) -> list[str]:
    """The convert call: cut, resample, channel count, the format's encoder and bitrate."""
    try:
        codec = CODECS[fmt]
    except KeyError:
        known = ", ".join(sorted(CODECS))
        raise ValueError(f"unknown format {fmt!r} (known: {known})") from None
    args = ["-i", str(input)]
    start_s, end_s = cut
    if start_s is not None:
        args.extend(["-ss", num(start_s)])
    if end_s is not None:
        args.extend(["-to", num(end_s)])
    if sample_rate_hz is not None:
        args.extend(["-ar", num(sample_rate_hz)])
    if channels is not None:
        args.extend(["-ac", num(channels)])
    args.extend(["-c:a", codec])
    if fmt in LOSSY:
        args.extend(["-b:a", f"{int(bitrate_kbps)}k"])
    args.append(str(output))
    return args


def version_line(text: str) -> str:
    """The first line of ``ffmpeg -version``: the version line every record carries."""
    lines = text.splitlines()
    return lines[0].strip() if lines else ""


def version_id(text: str) -> str:
    """The build token after ``ffmpeg version``, e.g. ``7.0.2-static``."""
    rest = version_line(text).partition("ffmpeg version")[2]
    return rest.split()[0] if rest.strip() else ""


def encoder_names(text: str) -> set[str]:
    """The encoder names ``ffmpeg -encoders`` lists (its six-flag column first)."""
    names: set[str] = set()
    for line in text.splitlines():
        match = _ENCODER_LINE.match(line)
        if match is not None and match.group(1) != "=":
            names.add(match.group(1))
    return names


#: The room reverb's tail: the output lasts the clip plus this, so the reverb is not cut.
FX_TAIL_S: Final[float] = 0.35
#: Fade in and out at the edges of a windowed reverb.
FX_WINDOW_FADE_S: Final[float] = 0.03
#: Pure convolution: afir with dry=0 is silent, dry=1 wet=1 gives the reverberated signal alone.
_FX_CONVOLVE: Final[str] = "afir=dry=1:wet=1:gtype=none:irnorm=-1:irfmt=mono"


def fx_filtergraph(
    wet: float,
    ir_dur_s: float,
    *,
    window: tuple[float, float] | None = None,
    sample_rate_hz: int = 48000,
    tail_s: float = FX_TAIL_S,
) -> str:
    """The reverb graph: dry clip plus its convolved copy at ``wet``, over the clip and a tail.

    Input 0 is the clip, input 1 the impulse response. Without ``window`` the
    whole clip is convolved; with ``(start, end)`` only that span is, faded at
    both edges and delayed back to ``start``, its tail ringing past ``end``.
    """
    gain = f"volume={num(wet)}"
    head = f"[0:a]apad=pad_dur={num(tail_s)},asplit=2[dry][w];"
    mix = "[dry][wet]amix=inputs=2:normalize=0:duration=first[out]"
    if window is None:
        return f"{head}[w][1:a]{_FX_CONVOLVE},{gain}[wet];{mix}"
    start, end = window
    span = end - start
    fade = min(FX_WINDOW_FADE_S, span / 2)
    fade_out_at = max(0.0, span - fade)
    pad = max(tail_s, ir_dur_s + 0.1)
    delay = int(round(start * sample_rate_hz))
    cut = (
        f"[w]atrim=start={num(start)}:end={num(end)},asetpts=PTS-STARTPTS,"
        f"afade=t=in:st=0:d={num(fade)},afade=t=out:st={num(fade_out_at)}:d={num(fade)},"
        f"apad=pad_dur={num(pad)}[ws];"
    )
    return f"{head}{cut}[ws][1:a]{_FX_CONVOLVE},{gain},adelay={delay}S:all=1[wet];{mix}"


def fx_args(source: Path, impulse: Path, output: Path, filtergraph: str) -> list[str]:
    """The reverb call: clip and impulse response in, the graph's ``[out]``, 32-bit float WAV."""
    return [
        "-i",
        str(source),
        "-i",
        str(impulse),
        "-filter_complex",
        filtergraph,
        "-map",
        "[out]",
        "-c:a",
        "pcm_f32le",
        str(output),
    ]


def fx_finalize_args(raw: Path, output: Path, gain_db: float | None = None) -> list[str]:
    """The last call: an optional volume step, then 16-bit PCM at the raw rate and channels."""
    args = ["-i", str(raw)]
    if gain_db is not None:
        args.extend(["-af", f"volume={num(gain_db)}dB"])
    args.extend(["-c:a", "pcm_s16le", str(output)])
    return args
