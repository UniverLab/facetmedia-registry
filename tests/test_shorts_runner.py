"""The shorts runner against the package environment, no display, no GPU.

The runner is a subprocess of the package's own python (pinned NumPy,
soundfile, Pillow and imageio-ffmpeg). Its ``PYTHONPATH`` carries a
stub ``facet_runner_sdk`` (the pull-time SDK surface), so the tests
prove the run writes a 1080x1920 H.264/AAC MP4 with a cover and a
record, the word cues match the words sidecar timing, verify accepts a
live render and refuses a missing cover, the length guard fires, the
previews match the video schema, and the doctor checks pass.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import struct
import subprocess
import tomllib
import wave
from pathlib import Path
from typing import Any

import imageio_ffmpeg
import PIL.Image
import pytest

ROOT = Path(__file__).resolve().parents[1]
WIDTH = 1080
HEIGHT = 1920
PACKAGE = ROOT / "packages" / "shorts"
RUNNER = PACKAGE / "runner.py"
PYTHON = PACKAGE / ".venv" / "bin" / "python"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
VIDEO_SCHEMA: dict[str, Any] = json.loads(
    (ROOT / "schemas" / "preview" / "video.schema.json").read_text(encoding="utf-8")
)
DURATION_TOL_S = 0.2
CUE_EPS_S = 0.05
BURN_IN_MIN_COLORS = 10
SEGMENT_COUNT = 2
FPS = 30
PREVIEW_FIELDS = set(VIDEO_SCHEMA["required"])
DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
SIZE_RE = re.compile(r"(?:^|[\s,])(\d{2,5})x(\d{2,5})(?=[\s,]|$)")
VIDEO_RE = re.compile(r"Stream\s+#\d+:\d+[^:]*:\s*Video:\s*([^\s,(]+)(.*)$", re.MULTILINE)
AUDIO_RE = re.compile(r"Stream\s+#\d+:\d+[^:]*:\s*Audio:\s*([^\s,(]+)", re.MULTILINE)
CUE_RE = re.compile(
    r"(\d+)\n(\d+):(\d+):(\d+),(\d+) --> (\d+):(\d+):(\d+),(\d+)\n(.+?)(?:\n\n|\n?$)"
)

pytestmark = pytest.mark.skipif(
    not PYTHON.exists(), reason="sync the package env with `uv sync --project packages/shorts`"
)

#: The pull-time SDK surface the runner touches; the real one is copied in.
STUB_SDK = """
import json
import sys
from pathlib import Path


class Request:
    def __init__(self, data):
        self.verb = str(data.get("verb", ""))
        self.capability = str(data.get("capability", ""))
        self.depth = str(data.get("depth", "quick"))
        self.inputs = dict(data.get("inputs") or {})
        self.out_dir = Path(str(data.get("out_dir", "")))
        self.piece_dir = Path(str(data.get("piece_dir", "")))
        self.assets = [Path(str(item)) for item in data.get("assets") or []]
        self._models = {str(k): Path(str(v)) for k, v in (data.get("models") or {}).items()}

    @classmethod
    def from_file(cls, path):
        return cls(json.loads(Path(path).read_text()))

    def model_path(self, model_id):
        return self._models[model_id]


class Runner:
    def __init__(self):
        self._verbs = {}

    def verb(self, name):
        def register(function):
            self._verbs[name] = function
            return function

        return register

    def run(self, argv):
        verb, *rest = argv
        values = {rest[index]: rest[index + 1] for index in range(0, len(rest), 2)}
        result = self._verbs[verb](Request.from_file(values["--input"]))
        Path(values["--result"]).write_text(json.dumps(result))
        return 0

    def main(self):
        raise SystemExit(self.run(sys.argv[1:]))
"""


def _stub_dir(tmp_path: Path) -> Path:
    """A directory holding the stub SDK, for PYTHONPATH."""
    folder = tmp_path / "stub-modules"
    folder.mkdir(exist_ok=True)
    (folder / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    return folder


def _ffmpeg_exe() -> str:
    """The bundled static FFmpeg binary from the root environment."""
    return str(imageio_ffmpeg.get_ffmpeg_exe())


def _wav(path: Path, seconds: float, hz: float) -> None:
    """A mono 16-bit tone with a slow tremolo, standing in for narration."""
    rate = 44100
    count = int(seconds * rate)
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        frames = bytearray()
        for index in range(count):
            tick = index / rate
            envelope = 0.5 + 0.5 * math.sin(2 * math.pi * 2 * tick)
            sample = int(12000 * envelope * math.sin(2 * math.pi * hz * tick))
            frames += struct.pack("<h", sample)
        handle.writeframes(bytes(frames))


def _still(path: Path, color: tuple[int, int, int]) -> None:
    """A small synthetic still, standing in for fetched stock media."""
    PIL.Image.new("RGB", (320, 240), color).save(path)


def _clip(path: Path, seconds: float = 1.0) -> None:
    """A small synthetic video clip, standing in for fetched stock media."""
    subprocess.run(
        [
            _ffmpeg_exe(),
            "-nostdin",
            "-hide_banner",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size=320x240:rate=15:duration={seconds}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        capture_output=True,
        check=True,
    )


def _inputs(**overrides: Any) -> dict[str, Any]:
    """A valid script piece; callers override what they probe."""
    base: dict[str, Any] = {
        "script": "hello bright world of vertical shorts",
        "narration": "voice.wav",
        "media": ["still.png"],
        "name": "hello-short",
    }
    base.update(overrides)
    return base


def _request(
    verb: str,
    out_dir: Path,
    piece_dir: Path,
    inputs: dict[str, Any],
    assets: tuple[Path, ...] = (),
    depth: str = "quick",
) -> dict[str, Any]:
    return {
        "protocol": 1,
        "verb": verb,
        "capability": "shorts.render",
        "depth": depth,
        "inputs": inputs,
        "out_dir": str(out_dir),
        "piece_dir": str(piece_dir),
        "models": {},
        "assets": [str(path) for path in assets],
    }


def _call(
    stub_dir: Path,
    verb: str,
    request: dict[str, Any],
    tmp_path: Path,
    tag: str,
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
    input_path = tmp_path / f"{tag}-{verb}-request.json"
    result_path = tmp_path / f"{tag}-{verb}-result.json"
    input_path.write_text(json.dumps(request), encoding="utf-8")
    result_path.unlink(missing_ok=True)
    env = {**os.environ, "PYTHONPATH": str(stub_dir)}
    done = subprocess.run(
        [str(PYTHON), str(RUNNER), verb, "--input", str(input_path), "--result", str(result_path)],
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else None
    return done, result


def _piece(tmp_path: Path, tag: str, seconds: float = 1.5) -> Path:
    """A piece dir holding narration, a still and a clip."""
    piece = tmp_path / f"piece-{tag}"
    piece.mkdir(exist_ok=True)
    _wav(piece / "voice.wav", seconds, 440.0)
    _wav(piece / "music.wav", seconds, 110.0)
    _still(piece / "still.png", (30, 90, 160))
    _still(piece / "still-b.png", (160, 60, 40))
    _clip(piece / "clip.mp4", seconds)
    return piece


def _run(
    tmp_path: Path, inputs: dict[str, Any], tag: str, seconds: float = 1.5
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None, Path]:
    """One ``run`` against a fresh piece and out dir."""
    stub_dir = _stub_dir(tmp_path)
    piece = _piece(tmp_path, tag, seconds)
    out = tmp_path / f"out-{tag}"
    out.mkdir()
    request = _request("run", out, piece, inputs)
    done, result = _call(stub_dir, "run", request, tmp_path, tag)
    return done, result, out


def _verify(
    tmp_path: Path,
    stub_dir: Path,
    out: Path,
    piece: Path,
    inputs: dict[str, Any],
    asset: str,
    tag: str,
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
    request = _request("verify", out, piece, inputs, assets=(out / asset,))
    return _call(stub_dir, "verify", request, tmp_path, f"{tag}-verify")


def _probe(path: Path) -> dict[str, Any]:
    """Parse ``ffmpeg -i`` stderr into duration, size and codecs."""
    done = subprocess.run(
        [_ffmpeg_exe(), "-nostdin", "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    stderr = done.stderr or ""
    props: dict[str, Any] = {}
    match = DURATION_RE.search(stderr)
    if match:
        hours, minutes, seconds = match.groups()
        props["duration_s"] = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    video = VIDEO_RE.search(stderr)
    if video:
        props["video_codec"] = video.group(1)
        size = SIZE_RE.search(video.group(2))
        if size:
            props["width"] = int(size.group(1))
            props["height"] = int(size.group(2))
    audio = AUDIO_RE.search(stderr)
    if audio:
        props["audio_codec"] = audio.group(1)
    return props


def _stamp_to_s(parts: tuple[str, ...]) -> float:
    """An SRT timestamp's four groups as seconds."""
    hours, minutes, seconds, millis = (int(group) for group in parts)
    return hours * 3600 + minutes * 60 + seconds + millis / 1000.0


def _parse_srt(path: Path) -> list[tuple[str, float, float]]:
    """Every cue as (word, start_s, end_s), in file order."""
    cues = []
    for match in CUE_RE.finditer(path.read_text(encoding="utf-8")):
        _number, *groups, word = match.groups()
        start = _stamp_to_s(tuple(groups[:4]))
        end = _stamp_to_s(tuple(groups[4:8]))
        cues.append((word, start, end))
    return cues


def test_run_writes_a_vertical_mp4_with_sidecars(tmp_path: Path) -> None:
    done, result, out = _run(tmp_path, _inputs(), "script-still")
    assert done.returncode == 0, done.stderr
    assert result is not None
    assert result["tool"] == {"name": "Shorts", "version": MANIFEST["version"]}
    assert [asset["file"] for asset in result["assets"]] == ["hello-short.mp4"]
    asset = result["assets"][0]
    assert asset["kind"] == "video"
    assert asset["mime"] == "video/mp4"
    assert asset["seed"] == 0
    assert (asset["properties"]["width"], asset["properties"]["height"]) == (WIDTH, HEIGHT)
    for sidecar in ("hello-short.jpg", "hello-short.srt", "hello-short.words.json"):
        assert (out / sidecar).stat().st_size > 0, sidecar
    assert (out / "hello-short.facet.json").stat().st_size > 0


def test_canvas_codecs_and_duration(tmp_path: Path) -> None:
    done, result, out = _run(tmp_path, _inputs(media=["clip.mp4"]), "script-clip")
    assert done.returncode == 0, done.stderr
    assert result is not None
    props = _probe(out / "hello-short.mp4")
    assert (props["width"], props["height"]) == (WIDTH, HEIGHT)
    assert props["video_codec"] == "h264"
    assert props["audio_codec"] == "aac"
    narration = _probe(tmp_path / "piece-script-clip" / "voice.wav")
    assert abs(props["duration_s"] - narration["duration_s"]) <= DURATION_TOL_S


def test_cues_match_words_timing(tmp_path: Path) -> None:
    done, result, out = _run(tmp_path, _inputs(), "script-cues")
    assert done.returncode == 0, done.stderr
    assert result is not None
    words_doc = json.loads((out / "hello-short.words.json").read_text(encoding="utf-8"))
    timed = [
        (word["word"], word["start_s"], word["end_s"])
        for seg in words_doc["segments"]
        for word in seg["words"]
    ]
    assert [word for word, _s, _e in timed] == _inputs()["script"].split()
    cues = _parse_srt(out / "hello-short.srt")
    assert len(cues) == len(timed)
    for (cue_word, cue_start, cue_end), (word, start, end) in zip(cues, timed, strict=True):
        assert cue_word == word
        assert abs(cue_start - start) < CUE_EPS_S
        assert abs(cue_end - end) < CUE_EPS_S
    assert abs(timed[0][1] - 0.0) < CUE_EPS_S
    narration = _probe(tmp_path / "piece-script-cues" / "voice.wav")
    assert abs(timed[-1][2] - narration["duration_s"]) < CUE_EPS_S


def test_cover_and_record(tmp_path: Path) -> None:
    done, result, out = _run(tmp_path, _inputs(), "script-record")
    assert done.returncode == 0, done.stderr
    assert result is not None
    cover = out / "hello-short.jpg"
    assert cover.stat().st_size > 0
    with PIL.Image.open(cover) as img:
        assert img.size[0] > 0
    record = json.loads((out / "hello-short.facet.json").read_text(encoding="utf-8"))
    assert record["tool"] == {"name": "Shorts", "version": MANIFEST["version"]}
    assert record["sha256"] == hashlib.sha256((out / "hello-short.mp4").read_bytes()).hexdigest()
    provenance = record["provenance"]
    assert provenance["capability"] == "shorts.render"
    assert provenance["script_sha256"] == hashlib.sha256(_inputs()["script"].encode()).hexdigest()
    piece = tmp_path / "piece-script-record"
    assert (
        provenance["voice_sha256"] == hashlib.sha256((piece / "voice.wav").read_bytes()).hexdigest()
    )
    assert provenance["media_sha256"] == [
        hashlib.sha256((piece / "still.png").read_bytes()).hexdigest()
    ]
    assert provenance["music_sha256"] is None


def test_segments_mode_keeps_per_segment_media(tmp_path: Path) -> None:
    inputs = {
        "segments": [
            {"text": "hello bright world", "media": "still.png"},
            {"text": "each line keeps its visual", "media": "still-b.png"},
        ],
        "narration": "voice.wav",
        "name": "segments",
    }
    done, result, out = _run(tmp_path, inputs, "segments")
    assert done.returncode == 0, done.stderr
    assert result is not None
    assert result["assets"][0]["params"]["segments"] == SEGMENT_COUNT
    props = _probe(out / "segments.mp4")
    assert (props["width"], props["height"]) == (WIDTH, HEIGHT)
    cues = _parse_srt(out / "segments.srt")
    assert [word for word, _s, _e in cues] == [
        "hello",
        "bright",
        "world",
        "each",
        "line",
        "keeps",
        "its",
        "visual",
    ]


def test_music_bed_ducks_under_narration(tmp_path: Path) -> None:
    inputs = _inputs(music="music.wav", name="music")
    done, result, out = _run(tmp_path, inputs, "music")
    assert done.returncode == 0, done.stderr
    assert result is not None
    props = _probe(out / "music.mp4")
    assert props["audio_codec"] == "aac"
    narration = _probe(tmp_path / "piece-music" / "voice.wav")
    assert abs(props["duration_s"] - narration["duration_s"]) <= DURATION_TOL_S
    record = json.loads((out / "music.facet.json").read_text(encoding="utf-8"))
    assert record["provenance"]["music_sha256"] is not None


def test_run_refuses_a_script_past_the_maximum(tmp_path: Path) -> None:
    stub_dir = _stub_dir(tmp_path)
    piece = _piece(tmp_path, "too-long")
    out = tmp_path / "out-too-long"
    out.mkdir()
    request = _request("run", out, piece, _inputs(script="x" * 2001))
    done, _result = _call(stub_dir, "run", request, tmp_path, "too-long")
    assert done.returncode != 0
    assert "E_SHORT_TOO_LONG" in done.stderr


def test_run_refuses_missing_and_ambiguous_inputs(tmp_path: Path) -> None:
    stub_dir = _stub_dir(tmp_path)
    piece = _piece(tmp_path, "refused")
    out = tmp_path / "out-refused"
    out.mkdir()
    missing = _inputs(narration="nope.wav")
    done, _result = _call(stub_dir, "run", _request("run", out, piece, missing), tmp_path, "r1")
    assert done.returncode != 0
    both = _inputs(segments=[{"text": "hi", "media": "still.png"}])
    done, _result = _call(stub_dir, "run", _request("run", out, piece, both), tmp_path, "r2")
    assert done.returncode != 0
    neither = {"narration": "voice.wav", "media": ["still.png"], "name": "x"}
    done, _result = _call(stub_dir, "run", _request("run", out, piece, neither), tmp_path, "r3")
    assert done.returncode != 0


def test_verify_accepts_a_live_render(tmp_path: Path) -> None:
    done, result, out = _run(tmp_path, _inputs(), "verify-ok")
    assert done.returncode == 0, done.stderr
    assert result is not None
    stub_dir = _stub_dir(tmp_path)
    piece = tmp_path / "piece-verify-ok"
    done, verdict = _verify(tmp_path, stub_dir, out, piece, _inputs(), "hello-short.mp4", "ok")
    assert done.returncode == 0, done.stderr
    assert verdict is not None
    (entry,) = verdict["assets"]
    assert entry["file"] == "hello-short.mp4"
    assert entry["passed"] is True
    assert entry["metrics"]["width"] == WIDTH
    assert entry["metrics"]["height"] == HEIGHT
    assert entry["metrics"]["audio_codec"]
    assert entry["metrics"]["cover"] is True
    assert entry["metrics"]["record"] is True


def test_verify_rejects_a_missing_cover(tmp_path: Path) -> None:
    done, result, out = _run(tmp_path, _inputs(), "verify-cover")
    assert done.returncode == 0, done.stderr
    assert result is not None
    (out / "hello-short.jpg").unlink()
    stub_dir = _stub_dir(tmp_path)
    piece = tmp_path / "piece-verify-cover"
    done, verdict = _verify(tmp_path, stub_dir, out, piece, _inputs(), "hello-short.mp4", "cover")
    assert done.returncode == 0, done.stderr
    assert verdict is not None
    (entry,) = verdict["assets"]
    assert entry["passed"] is False
    assert entry["metrics"]["cover"] is False


def test_preview_matches_the_video_schema(tmp_path: Path) -> None:
    done, result, out = _run(tmp_path, _inputs(), "preview")
    assert done.returncode == 0, done.stderr
    assert result is not None
    stub_dir = _stub_dir(tmp_path)
    piece = tmp_path / "piece-preview"
    request = _request("preview", out, piece, _inputs(), assets=(out / "hello-short.mp4",))
    done, preview = _call(stub_dir, "preview", request, tmp_path, "preview")
    assert done.returncode == 0, done.stderr
    assert preview is not None
    data = json.loads((out / "hello-short.mp4.preview.json").read_text(encoding="utf-8"))
    assert set(data) == PREVIEW_FIELDS
    assert data["kind"] == "video"
    assert data["name"] == "hello-short"
    assert data["prompt"] == "render video hello-short"
    assert data["seed"] == 0
    assert (data["width"], data["height"]) == (WIDTH, HEIGHT)
    assert data["fps"] == FPS


def test_doctor_quick_checks_the_environment(tmp_path: Path) -> None:
    stub_dir = _stub_dir(tmp_path)
    out = tmp_path / "out-doctor"
    out.mkdir()
    piece = _piece(tmp_path, "doctor")
    request = _request("doctor", out, piece, {}, depth="quick")
    done, result = _call(stub_dir, "doctor", request, tmp_path, "doctor-quick")
    assert done.returncode == 0, done.stderr
    assert result is not None
    (check,) = result["checks"]
    assert check["name"] == "imports"
    assert check["ok"] is True


def test_doctor_full_renders_a_synthetic_short(tmp_path: Path) -> None:
    stub_dir = _stub_dir(tmp_path)
    out = tmp_path / "out-doctor-full"
    out.mkdir()
    piece = _piece(tmp_path, "doctor-full")
    request = _request("doctor", out, piece, {}, depth="full")
    done, result = _call(stub_dir, "doctor", request, tmp_path, "doctor-full")
    assert done.returncode == 0, done.stderr
    assert result is not None
    assert [check["name"] for check in result["checks"]] == ["imports", "render"]
    assert all(check["ok"] for check in result["checks"])


def _audio_md5(path: Path) -> str:
    """The md5 of a video's decoded audio, for comparing two mixes."""
    done = subprocess.run(
        [
            _ffmpeg_exe(),
            "-nostdin",
            "-hide_banner",
            "-i",
            str(path),
            "-map",
            "0:a",
            "-c:a",
            "pcm_s16le",
            "-f",
            "md5",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return (done.stdout or "").strip().split("=")[-1]


def _band_colors(video: Path, at_s: float, dest: Path) -> int:
    """Distinct colors in the bottom 600 px of one extracted frame."""
    subprocess.run(
        [
            _ffmpeg_exe(),
            "-nostdin",
            "-hide_banner",
            "-y",
            "-ss",
            str(at_s),
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-update",
            "1",
            str(dest),
        ],
        capture_output=True,
        check=True,
    )
    with PIL.Image.open(dest) as img:
        band = img.convert("RGB").crop((0, HEIGHT - 600, WIDTH, HEIGHT))
        colors = band.getcolors(maxcolors=1 << 20)
    return len(colors) if colors else 0


def test_captions_burn_into_the_chrome_safe_band(tmp_path: Path) -> None:
    done, result, out = _run(tmp_path, _inputs(), "burn-in")
    assert done.returncode == 0, done.stderr
    assert result is not None
    count = _band_colors(out / "hello-short.mp4", 0.75, tmp_path / "burn-in.png")
    assert count > BURN_IN_MIN_COLORS


def test_duck_db_changes_the_music_mix(tmp_path: Path) -> None:
    mixes = {}
    for tag, duck in (("duck-shallow", 0), ("duck-deep", -30)):
        done, result, out = _run(
            tmp_path, _inputs(music="music.wav", name=tag, **{"duck-db": duck}), tag
        )
        assert done.returncode == 0, done.stderr
        assert result is not None
        mixes[tag] = _audio_md5(out / f"{tag}.mp4")
    assert mixes["duck-shallow"] != mixes["duck-deep"]


def test_the_bundled_example_renders_and_verifies(tmp_path: Path) -> None:
    stub_dir = _stub_dir(tmp_path)
    piece = tmp_path / "piece-fixture"
    piece.mkdir(exist_ok=True)
    example = PACKAGE / "examples"
    for name in ("voice.wav", "still-a.png", "still-b.png"):
        (piece / name).write_bytes((example / name).read_bytes())
    out = tmp_path / "out-fixture"
    out.mkdir()
    data = tomllib.loads((example / "render.toml").read_text(encoding="utf-8"))
    inputs = dict(data["inputs"])
    request = _request("run", out, piece, inputs)
    done, result = _call(stub_dir, "run", request, tmp_path, "fixture")
    assert done.returncode == 0, done.stderr
    assert result is not None
    done, verdict = _verify(tmp_path, stub_dir, out, piece, inputs, "hello-short.mp4", "fixture")
    assert done.returncode == 0, done.stderr
    assert verdict is not None
    (entry,) = verdict["assets"]
    assert entry["passed"] is True
