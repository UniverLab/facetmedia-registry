"""The ffmpeg.fx room reverb, run through the package's own python and the bundled FFmpeg.

The fx module needs numpy, soundfile and pyloudnorm, which live in the package
environment, so every check runs as a subprocess of that environment's python
over a small driver script. The clips are synthesized here with the standard
library only (``wave``); no fixture, no model, no network.
"""

from __future__ import annotations

import json
import math
import struct
import subprocess
import wave
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "ffmpeg"
PYTHON = PACKAGE / ".venv" / "bin" / "python"
RATE = 16000
TAIL_S = 0.35
STEREO = 2
DURATION_TOL = 0.02
#: The window test's burst starts inside the [0.5, 1.0] window.
WINDOW_HIT_AT_S = 0.6
#: Levels in dBFS: the untouched part matches to this, the tail must ring above the floor.
SAME_LEVEL_DB = 0.5
#: Past end-s the reverb still rings well above digital silence (-160 dBFS).
RING_FLOOR_DB = -100.0
#: The window check of verification: the untouched part must stay under this.
WINDOW_DIFF_MAX_DBFS = -50.0
#: A clip lowered to the render ceiling lands between these peaks.
PEAK_LOW_DBFS = -1.01
PEAK_HIGH_DBFS = -1.0

DRIVER = r"""
import json, subprocess, sys
from pathlib import Path
sys.path[:0] = [sys.argv[1], sys.argv[2]]
import imageio_ffmpeg
import numpy, soundfile
import fx
from facet_lib import audiopreview

EXE = imageio_ffmpeg.get_ffmpeg_exe()

def ff(args):
    subprocess.run([EXE, "-nostdin", "-hide_banner", "-y", *args], check=True, capture_output=True)

def rms_db(x):
    rms = float(numpy.sqrt(numpy.mean(numpy.square(x)))) if len(x) else 0.0
    return round(20 * numpy.log10(rms), 2) if rms > 0 else -160.0

req = json.loads(Path(sys.argv[3]).read_text())
op = req["op"]
if op == "render":
    out = Path(req["out"]); out.mkdir(parents=True, exist_ok=True)
    try:
        names = [p.name for p in fx.render_clips(req["params"], out, ff)]
        print(json.dumps({"names": names, "written": sorted(p.name for p in out.iterdir())}))
    except ValueError as err:
        print(json.dumps({"error": str(err), "written": sorted(p.name for p in out.iterdir())}))
elif op == "verify":
    tmp = Path(req["tmp"]); tmp.mkdir(parents=True, exist_ok=True)
    result = fx.verify_fx(req["params"], Path(req["path"]), tmp, ff)
    print(json.dumps(result))
elif op == "ir":
    ir = fx.generate_ir(req["room"], req["rate"])
    nz = [(int(i), float(v)) for i, v in enumerate(ir) if float(v) != 0.0]
    print(json.dumps({"len": len(ir), "nonzero": nz}))
elif op == "wet":
    room, wet = fx.room_and_wet(req["params"])
    print(json.dumps({"room": room, "wet": wet}))
elif op == "stats":
    samples, rate = audiopreview.read_wav(Path(req["path"]))
    windows = [[rms_db(samples[int(a * rate):int(b * rate)]) for a, b in req["windows"]]]
    print(json.dumps({
        "duration_s": round(audiopreview.duration_s(samples, rate), 3),
        "peak_dbfs": round(audiopreview.peak_dbfs(samples), 3),
        "channels": audiopreview.channels(samples),
        "rms_db": windows[0],
    }))
"""


def _stub_dir(tmp_path: Path) -> Path:
    """The registry's real audiopreview, under the name the package imports it by."""
    stub = tmp_path / "stub"
    (stub / "facet_lib").mkdir(parents=True, exist_ok=True)
    (stub / "facet_lib" / "__init__.py").write_text("", encoding="utf-8")
    source = (ROOT / "lib" / "audiopreview.py").read_text(encoding="utf-8")
    (stub / "facet_lib" / "audiopreview.py").write_text(source, encoding="utf-8")
    return stub


def _write_wav(path: Path, samples: list[float], rate: int = RATE) -> Path:
    frames = b"".join(struct.pack("<h", round(max(-1.0, min(1.0, s)) * 32767)) for s in samples)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(frames)
    return path


def _burst(seconds: float, start: float, length: float, amplitude: float = 0.5) -> list[float]:
    """Silence with one 440 Hz burst, so the reverb has a clear onset and a quiet tail to fill."""
    total = int(seconds * RATE)
    first = int(start * RATE)
    count = int(length * RATE)
    return [
        amplitude * math.sin(2 * math.pi * 440 * n / RATE) if first <= n < first + count else 0.0
        for n in range(total)
    ]


def _run(tmp_path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    driver = tmp_path / "driver.py"
    driver.write_text(DRIVER, encoding="utf-8")
    request = tmp_path / f"request-{len(list(tmp_path.glob('request-*.json')))}.json"
    request.write_text(json.dumps(payload), encoding="utf-8")
    done = subprocess.run(
        [str(PYTHON), "-I", str(driver), str(_stub_dir(tmp_path)), str(PACKAGE), str(request)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def _render(
    tmp_path: Path,
    clips: list[dict[str, Any]],
    room: str = "small",
    wet: float | None = None,
):
    out = tmp_path / "out"
    params: dict[str, Any] = {"room": room, "clip": clips}
    if wet is not None:
        params["wet"] = wet
    return _run(tmp_path, {"op": "render", "out": str(out), "params": params}), out, params


def _ir(tmp_path: Path, room: str, rate: int) -> dict[str, Any]:
    return _run(tmp_path, {"op": "ir", "room": room, "rate": rate})


def _wet(tmp_path: Path, params: dict[str, Any]) -> dict[str, Any]:
    return _run(tmp_path, {"op": "wet", "params": params})


def _stats(tmp_path: Path, path: Path, windows: list[list[float]]) -> dict[str, Any]:
    return _run(tmp_path, {"op": "stats", "path": str(path), "windows": windows})


def test_whole_clip_reverb_passes_its_verification(tmp_path: Path) -> None:
    src = _write_wav(tmp_path / "hit.wav", _burst(2.0, 0.2, 0.3))
    result, out, params = _render(tmp_path, [{"name": "hit", "audio": str(src)}])
    assert result["names"] == ["hit.wav"]
    verdict = _run(
        tmp_path,
        {
            "op": "verify",
            "params": params,
            "path": str(out / "hit.wav"),
            "tmp": str(tmp_path / "v"),
        },
    )
    assert verdict["passed"] is True, verdict
    assert verdict["reason"] is None
    assert verdict["metrics"]["lufs"] >= verdict["metrics"]["source_lufs"] - 1.0


def _window_source(path: Path) -> Path:
    """A burst before the window (0.2 s) and one inside it (0.6 s), to test both sides."""
    early = _burst(2.0, 0.2, 0.05)
    inside = _burst(2.0, WINDOW_HIT_AT_S, 0.2)
    return _write_wav(path, [a + b for a, b in zip(early, inside, strict=True)])


def test_window_leaves_the_part_before_start_unchanged_and_rings_after_end(tmp_path: Path) -> None:
    src = _window_source(tmp_path / "hit.wav")
    result, out, _ = _render(
        tmp_path, [{"name": "hit", "audio": str(src), "start-s": 0.5, "end-s": 1.0}]
    )
    assert result["names"] == ["hit.wav"]
    before = _stats(tmp_path, out / "hit.wav", [[0.0, 0.45]])["rms_db"][0]
    source_before = _stats(tmp_path, src, [[0.0, 0.45]])["rms_db"][0]
    assert source_before > RING_FLOOR_DB
    assert abs(before - source_before) < SAME_LEVEL_DB
    after = _stats(tmp_path, out / "hit.wav", [[1.0, 1.3]])["rms_db"][0]
    assert after > RING_FLOOR_DB


def test_a_windowed_reverb_passes_its_verification(tmp_path: Path) -> None:
    src = _window_source(tmp_path / "hit.wav")
    _, out, params = _render(
        tmp_path, [{"name": "hit", "audio": str(src), "start-s": 0.5, "end-s": 1.0}]
    )
    verdict = _run(
        tmp_path,
        {
            "op": "verify",
            "params": params,
            "path": str(out / "hit.wav"),
            "tmp": str(tmp_path / "v"),
        },
    )
    assert verdict["passed"] is True, verdict
    assert verdict["metrics"]["window_diff_dbfs"] < WINDOW_DIFF_MAX_DBFS


def test_output_lasts_the_clip_plus_the_tail(tmp_path: Path) -> None:
    src = _write_wav(tmp_path / "hit.wav", _burst(2.0, 0.2, 0.3))
    _, out, _ = _render(tmp_path, [{"name": "hit", "audio": str(src)}])
    duration = _stats(tmp_path, out / "hit.wav", [[0.0, 0.1]])["duration_s"]
    assert abs(duration - (2.0 + TAIL_S)) <= DURATION_TOL


def test_same_input_gives_the_same_output(tmp_path: Path) -> None:
    src = _write_wav(tmp_path / "hit.wav", _burst(2.0, 0.2, 0.3))
    _, first, _ = _render(tmp_path / "a", [{"name": "hit", "audio": str(src)}])
    _, second, _ = _render(tmp_path / "b", [{"name": "hit", "audio": str(src)}])
    assert (first / "hit.wav").read_bytes() == (second / "hit.wav").read_bytes()


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"start-s": 0.5}, "given together"),
        ({"end-s": 1.0}, "given together"),
        ({"start-s": -0.1, "end-s": 1.0}, "start-s must be 0 or more"),
        ({"start-s": 1.0, "end-s": 1.0}, "end-s must be greater than start-s"),
        ({"start-s": 0.5, "end-s": 2.5}, "past the clip's end"),
    ],
)
def test_invalid_windows_are_refused_before_any_audio_is_written(
    tmp_path: Path, fields: dict[str, float], message: str
) -> None:
    src = _write_wav(tmp_path / "hit.wav", _burst(2.0, 0.2, 0.3))
    result, out, _ = _render(tmp_path, [{"name": "hit", "audio": str(src), **fields}])
    assert message in result["error"]
    assert result["written"] == []
    assert not (out / "hit.wav").exists()


def test_a_silent_clip_is_refused(tmp_path: Path) -> None:
    src = _write_wav(tmp_path / "quiet.wav", [0.0] * RATE)
    result, _, _ = _render(tmp_path, [{"name": "quiet", "audio": str(src)}])
    assert "silent" in result["error"]
    assert result["written"] == []


def test_an_unknown_room_is_refused(tmp_path: Path) -> None:
    src = _write_wav(tmp_path / "hit.wav", _burst(2.0, 0.2, 0.3))
    result, _, _ = _render(tmp_path, [{"name": "hit", "audio": str(src)}], room="hall")
    assert "room must be one of small, medium, accent" in result["error"]


def test_medium_rings_longer_than_small(tmp_path: Path) -> None:
    src = _write_wav(tmp_path / "hit.wav", _burst(2.0, 0.05, 0.05))
    _, small, _ = _render(tmp_path / "s", [{"name": "hit", "audio": str(src)}], room="small")
    _, medium, _ = _render(tmp_path / "m", [{"name": "hit", "audio": str(src)}], room="medium")
    tail = [[0.3, 0.6]]
    small_tail = _stats(tmp_path, small / "hit.wav", tail)["rms_db"][0]
    medium_tail = _stats(tmp_path, medium / "hit.wav", tail)["rms_db"][0]
    assert medium_tail > small_tail + 3.0


def test_a_loud_clip_is_lowered_to_minus_one_dbfs(tmp_path: Path) -> None:
    src = _write_wav(tmp_path / "loud.wav", _burst(2.0, 0.0, 2.0, amplitude=0.99))
    _, out, _ = _render(tmp_path, [{"name": "loud", "audio": str(src)}], wet=1.0)
    peak = _stats(tmp_path, out / "loud.wav", [[0.0, 0.1]])["peak_dbfs"]
    assert PEAK_LOW_DBFS <= peak <= PEAK_HIGH_DBFS


@pytest.mark.parametrize(
    ("rate", "taps", "length"),
    [
        (16000, [720, 1280, 2000, 3040], 3041),
        (48000, [2160, 3840, 6000, 9120], 9121),
    ],
)
def test_generate_ir_accent_has_four_unit_taps(
    tmp_path: Path, rate: int, taps: list[int], length: int
) -> None:
    result = _ir(tmp_path, "accent", rate)
    assert result["len"] == length
    assert [index for index, _ in result["nonzero"]] == taps
    gains = [gain for _, gain in result["nonzero"]]
    assert gains == pytest.approx([0.235, 0.165, 0.106, 0.059])


def _click(seconds: float, at: float, amplitude: float = 0.5) -> list[float]:
    """Silence with one single-sample click, so each echo stands alone."""
    total = int(seconds * RATE)
    samples = [0.0] * total
    samples[int(at * RATE)] = amplitude
    return samples


#: The echo delays of the accent room, in seconds.
ACCENT_DELAYS = [0.045, 0.080, 0.125, 0.190]
#: Each echo's level relative to the click, in dB.
ACCENT_LEVELS_DB = [-12.58, -15.65, -19.49, -24.58]
#: Each echo must land within this of its reference level.
ECHO_LEVEL_TOL_DB = 0.5
#: Renders of one wet match to this; wet 1.0 over 0.3 differs by at least this.
SAME_WET_TOL_DB = 0.1
MIN_WET_STEP_DB = 3.0


def test_accent_renders_four_echoes_at_the_reference_levels(tmp_path: Path) -> None:
    src = _write_wav(tmp_path / "click.wav", _click(1.0, 0.2))
    result, out, _ = _render(tmp_path, [{"name": "click", "audio": str(src)}], room="accent")
    assert result["names"] == ["click.wav"]
    windows = [[0.195, 0.205]] + [[0.2 + d - 0.005, 0.2 + d + 0.005] for d in ACCENT_DELAYS]
    levels = _stats(tmp_path, out / "click.wav", windows)["rms_db"]
    for level, expected in zip(levels[1:], ACCENT_LEVELS_DB, strict=True):
        assert abs((level - levels[0]) - expected) < ECHO_LEVEL_TOL_DB


@pytest.mark.parametrize(("room", "default"), [("small", 0.3), ("medium", 0.3), ("accent", 1.0)])
def test_a_missing_wet_falls_back_to_the_room_default(
    tmp_path: Path, room: str, default: float
) -> None:
    assert _wet(tmp_path, {"room": room})["wet"] == pytest.approx(default)


def test_a_given_wet_overrides_the_room_default(tmp_path: Path) -> None:
    assert _wet(tmp_path, {"room": "accent", "wet": 0.7})["wet"] == pytest.approx(0.7)
    assert _wet(tmp_path, {"room": "small", "wet": 0.7})["wet"] == pytest.approx(0.7)


def test_small_without_wet_renders_like_wet_0_3(tmp_path: Path) -> None:
    """A missing wet renders exactly the room default; a given one is audible."""
    src = _write_wav(tmp_path / "click.wav", _click(1.0, 0.2))
    clip = {"name": "click", "audio": str(src)}
    first = _run(
        tmp_path,
        {
            "op": "render",
            "out": str(tmp_path / "o1"),
            "params": {"room": "small", "clip": [clip]},
        },
    )
    second = _run(
        tmp_path,
        {
            "op": "render",
            "out": str(tmp_path / "o2"),
            "params": {"room": "small", "wet": 0.3, "clip": [clip]},
        },
    )
    third = _run(
        tmp_path,
        {
            "op": "render",
            "out": str(tmp_path / "o3"),
            "params": {"room": "small", "wet": 1.0, "clip": [clip]},
        },
    )
    assert first["names"] == second["names"] == third["names"] == ["click.wav"]
    tail = [[0.3, 0.5]]
    default = _stats(tmp_path, tmp_path / "o1" / "click.wav", tail)["rms_db"][0]
    explicit = _stats(tmp_path, tmp_path / "o2" / "click.wav", tail)["rms_db"][0]
    louder = _stats(tmp_path, tmp_path / "o3" / "click.wav", tail)["rms_db"][0]
    assert abs(default - explicit) < SAME_WET_TOL_DB
    assert louder - default > MIN_WET_STEP_DB


def test_a_windowed_accent_passes_its_verification(tmp_path: Path) -> None:
    src = _window_source(tmp_path / "hit.wav")
    result, out, params = _render(
        tmp_path, [{"name": "hit", "audio": str(src), "start-s": 0.5, "end-s": 1.0}], room="accent"
    )
    assert result["names"] == ["hit.wav"]
    before = _stats(tmp_path, out / "hit.wav", [[0.0, 0.45]])["rms_db"][0]
    source_before = _stats(tmp_path, src, [[0.0, 0.45]])["rms_db"][0]
    assert abs(before - source_before) < SAME_LEVEL_DB
    verdict = _run(
        tmp_path,
        {
            "op": "verify",
            "params": params,
            "path": str(out / "hit.wav"),
            "tmp": str(tmp_path / "v"),
        },
    )
    assert verdict["passed"] is True, verdict


def test_a_whole_clip_accent_passes_its_verification(tmp_path: Path) -> None:
    src = _write_wav(tmp_path / "hit.wav", _burst(2.0, 0.2, 0.3))
    result, out, params = _render(tmp_path, [{"name": "hit", "audio": str(src)}], room="accent")
    assert result["names"] == ["hit.wav"]
    verdict = _run(
        tmp_path,
        {
            "op": "verify",
            "params": params,
            "path": str(out / "hit.wav"),
            "tmp": str(tmp_path / "v"),
        },
    )
    assert verdict["passed"] is True, verdict


def test_the_output_keeps_the_clip_channel_count(tmp_path: Path) -> None:
    stereo = tmp_path / "stereo.wav"
    frames = b"".join(
        struct.pack("<hh", round(0.5 * 32767 * math.sin(n / 10)), 0) for n in range(RATE)
    )
    with wave.open(str(stereo), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(frames)
    _, out, _ = _render(tmp_path, [{"name": "stereo", "audio": str(stereo)}])
    assert _stats(tmp_path, out / "stereo.wav", [[0.0, 0.1]])["channels"] == STEREO
