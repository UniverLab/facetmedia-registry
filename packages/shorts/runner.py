"""The shorts package runner: narrated vertical shorts on CPU.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull): ``run`` reframes each visual to a 1080x1920
center crop, concatenates them to the narration's length, mixes an
optional music bed ducked under the narration with a sidechain
compressor, spreads the script's words evenly across the narration into
a whisper-shaped words sidecar and a word-level SRT, burns the SRT with
libass, and writes a cover frame plus a ``.facet.json`` provenance
record; ``verify`` checks size, canvas, duration, audio stream, cover
and record; ``preview`` writes ``video`` preview JSON; ``doctor``
checks the binary and imports, rendering a 2 s synthetic short at full
depth. Word timings are an even spread, never a transcription: the
machine stays offline at render time.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import re
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import proxy_resolve
from facet_runner_sdk import Request, Runner

runner = Runner()

#: The preview records carry seed 0 (the render is deterministic).
SEED = 0
#: The vertical canvas every short renders to.
WIDTH = 1080
HEIGHT = 1920
#: Output frame rate and libx264 quality, fixed so renders compare.
FPS = 30
CRF = 23
#: The longest script the package renders, in characters.
MAX_SCRIPT_CHARS = 2000
#: The refusal token for over-long scripts, surfaced in the error message.
E_SHORT_TOO_LONG = "E_SHORT_TOO_LONG"
#: Burnt-in caption style: large words with chrome-safe margins.
FONT_SIZE = 48
MARGIN_V = 320
#: Verify tolerates this much drift between narration and MP4 duration.
DURATION_TOL_S = 0.2
#: The sidechain shape, the same value as ffmpeg.mix's duck default.
DEFAULT_DUCK_DB = -12.0
DUCK_THRESHOLD = 0.001
DUCK_ATTACK_MS = 20
DUCK_RELEASE_MS = 300
DUCK_MAKEUP = 1
LIMITER = 0.891251
#: Mono decode rate for the doctor's synthetic narration.
SAMPLE_RATE = 44100
_BAD_NAME = re.compile(r"[^a-z0-9-]+")
_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_SIZE_RE = re.compile(r"(?:^|[\s,])(\d{2,5})x(\d{2,5})(?=[\s,]|$)")
_FPS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*fps\b")
_TBR_RE = re.compile(r"(\d+(?:\.\d+)?)\s*tbr\b")
_VIDEO_RE = re.compile(r"Stream\s+#\d+:\d+[^:]*:\s*Video:\s*([^\s,(]+)(.*)$", re.MULTILINE)
_AUDIO_RE = re.compile(r"Stream\s+#\d+:\d+[^:]*:\s*Audio:\s*([^\s,(]+)", re.MULTILINE)
_COVER_AT_S = 0.5


def _exe() -> str:
    """Return the bundled static FFmpeg binary path from imageio-ffmpeg."""
    imageio_ffmpeg = importlib.import_module("imageio_ffmpeg")
    return str(imageio_ffmpeg.get_ffmpeg_exe())


def _numpy() -> Any:
    """Lazily import NumPy so doctor can report broken environments."""
    return importlib.import_module("numpy")


def _soundfile() -> Any:
    """Lazily import soundfile so doctor can report broken environments."""
    return importlib.import_module("soundfile")


def _pil_image() -> Any:
    """Lazily import PIL.Image so doctor can report broken environments."""
    return importlib.import_module("PIL.Image")


def _num(value: float) -> str:
    """A number for an ffmpeg argument, in the shortest exact form."""
    return f"{value:g}"


def _ffmpeg(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """Run one ffmpeg call; raise RuntimeError on non-zero exit."""
    done = subprocess.run(
        [_exe(), "-nostdin", "-hide_banner", "-y", *args],
        capture_output=True,
        text=True,
        start_new_session=True,
        check=False,
    )
    if done.returncode != 0:
        tail = (done.stderr or "")[-2000:].strip()
        raise RuntimeError(f"ffmpeg exited {done.returncode}: {tail}")
    return done


def _probe(path: Path) -> dict[str, Any]:
    """Parse ``ffmpeg -i`` stderr into duration, size, fps and codecs."""
    done = subprocess.run(
        [_exe(), "-nostdin", "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
        start_new_session=True,
        check=False,
    )
    stderr = done.stderr or ""
    props: dict[str, Any] = {}
    match = _DURATION_RE.search(stderr)
    if match:
        hours, minutes, seconds = match.groups()
        props["duration_s"] = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    video = _VIDEO_RE.search(stderr)
    if video:
        props["video_codec"] = video.group(1)
        rest = video.group(2)
        size = _SIZE_RE.search(rest)
        if size:
            props["width"] = int(size.group(1))
            props["height"] = int(size.group(2))
        fps = _FPS_RE.search(rest) or _TBR_RE.search(rest)
        if fps:
            props["fps"] = float(fps.group(1))
    audio = _AUDIO_RE.search(stderr)
    if audio:
        props["audio_codec"] = audio.group(1)
    return props


def _manifest() -> dict[str, Any]:
    """The parsed package.toml, for the tool identity."""
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _tool() -> dict[str, str]:
    manifest = _manifest()
    return {"name": str(manifest["tool_name"]), "version": str(manifest["version"])}


def _escape_subtitles_path(path: Path | str) -> str:
    """Escape a subtitle path for the FFmpeg ``subtitles`` filter value."""
    raw = str(path)
    return (
        raw.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace(",", "\\,")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace(";", "\\;")
        .replace(" ", "\\ ")
    )


def _resolve_path(piece_dir: Path, raw: object) -> Path:
    """Resolve a piece path input relative to ``piece_dir`` when relative."""
    path = Path(str(raw))
    return path if path.is_absolute() else (piece_dir / path).resolve()


def _sha256_file(path: Path) -> str:
    """The hex sha256 of a file's bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sha256_text(text: str) -> str:
    """The hex sha256 of a script's UTF-8 bytes."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _srt_stamp(seconds: float) -> str:
    """Seconds as an SRT ``HH:MM:SS,mmm`` timestamp."""
    total_ms = max(0, int(round(seconds * 1000)))
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


@dataclass(frozen=True)
class Slice:
    """One time slice: its words and the visual shown while they sound."""

    words: tuple[str, ...]
    media: Path
    start_s: float
    end_s: float


@dataclass(frozen=True)
class Spec:
    """The piece's resolved inputs; the filenames follow the asset name."""

    texts: tuple[str, ...]
    visuals: tuple[Path, ...]
    segmented: bool
    narration: Path
    music: Path | None
    duck_db: float
    name: str

    @property
    def filename(self) -> str:
        """The asset filename: ``<name>.mp4``."""
        return f"{self.name}.mp4"

    @property
    def script_text(self) -> str:
        """Every text joined, for the length guard and the record."""
        return " ".join(self.texts)


def _read_texts(params: Mapping[str, Any]) -> list[tuple[str, str | None]]:
    """The script as (text, media) pairs: segments, or one script + media."""
    script = params.get("script", "")
    segments = params.get("segments")
    has_script = isinstance(script, str) and bool(script.strip())
    has_segments = isinstance(segments, list) and len(segments) > 0
    if has_script and has_segments:
        raise ValueError("pass either script with media, or segments, never both")
    if not has_script and not has_segments:
        raise ValueError("the piece needs script with media, or segments")
    if has_segments:
        pairs: list[tuple[str, str | None]] = []
        for index, entry in enumerate(segments or []):
            if not isinstance(entry, Mapping):
                raise ValueError(f"segment {index}: want an object with text and media")
            text = entry.get("text", "")
            media = entry.get("media")
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"segment {index}: text is empty")
            if media is None:
                raise ValueError(f"segment {index}: media is missing")
            pairs.append((text, str(media)))
        return pairs
    media = params.get("media")
    if not isinstance(media, list) or not media:
        raise ValueError("a script piece needs at least one media visual")
    return [(str(script), None)]


def _guard_length(text: str) -> None:
    """Refuse scripts past MAX_SCRIPT_CHARS with the E_SHORT_TOO_LONG token."""
    if len(text) > MAX_SCRIPT_CHARS:
        raise ValueError(
            f"{E_SHORT_TOO_LONG}: script is {len(text)} chars, maximum is {MAX_SCRIPT_CHARS}"
        )


def _check_file(piece_dir: Path, raw: object, label: str) -> Path:
    """Resolve one piece path input and refuse it when it is not a file."""
    path = _resolve_path(piece_dir, raw)
    if not path.is_file():
        raise ValueError(f"{raw}: {label} file not found")
    return path


def _resolve(params: dict[str, Any], piece_dir: Path) -> Spec:
    """Fold defaults over the piece inputs and check paths and the guard."""
    pairs = _read_texts(params)
    total = " ".join(text for text, _media in pairs)
    _guard_length(total)
    if not total.split():
        raise ValueError("the script has no words")
    narration = _check_file(piece_dir, params["narration"], "narration")
    if pairs[0][1] is not None:
        texts = tuple(text for text, _media in pairs)
        visuals = tuple(
            _check_file(piece_dir, raw, "media") for _text, raw in pairs if raw is not None
        )
        segmented = True
    else:
        texts = (total,)
        visuals = tuple(_check_file(piece_dir, raw, "media") for raw in (params.get("media") or []))
        segmented = False
    visuals = tuple(proxy_resolve._require_heavy(visual, piece_dir) for visual in visuals)
    music_raw = params.get("music")
    music = _check_file(piece_dir, music_raw, "music") if music_raw else None
    name = str(params["name"])
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
        raise ValueError(f"{name!r}: want a name matching ^[a-z0-9][a-z0-9-]*$")
    duck_db = float(params.get("duck-db", DEFAULT_DUCK_DB))
    return Spec(
        texts=texts,
        visuals=visuals,
        segmented=segmented,
        narration=narration,
        music=music,
        duck_db=duck_db,
        name=name,
    )


def _segment_end(index: int, count: int, cursor: float, share: float, total: float) -> float:
    """A segment slice's end: exact total on the last slice, share before."""
    if index == count - 1:
        return total
    return cursor + share


def _slice_segments(texts: Sequence[str], visuals: Sequence[Path], total_s: float) -> list[Slice]:
    """Segments mode: each visual keeps its text over a word-count slice."""
    counts = [len(text.split()) for text in texts]
    words_total = sum(counts)
    slices: list[Slice] = []
    cursor = 0.0
    for index, (text, visual) in enumerate(zip(texts, visuals, strict=True)):
        share = total_s * counts[index] / words_total
        end = _segment_end(index, len(texts), cursor, share, total_s)
        slices.append(Slice(words=tuple(text.split()), media=visual, start_s=cursor, end_s=end))
        cursor = end
    return slices


def _slice_script(words: list[str], visuals: Sequence[Path], total_s: float) -> list[Slice]:
    """Script mode: visuals share equal-duration slices; words fall by time."""
    width = total_s / len(visuals)
    buckets: list[list[str]] = [[] for _visual in visuals]
    per_word = total_s / len(words)
    for position, word in enumerate(words):
        slot = min(int(((position + 0.5) * per_word) / width), len(visuals) - 1)
        buckets[slot].append(word)
    slices = []
    for index, visual in enumerate(visuals):
        end = total_s if index == len(visuals) - 1 else (index + 1) * width
        slices.append(
            Slice(words=tuple(buckets[index]), media=visual, start_s=index * width, end_s=end)
        )
    return slices


def _bind_slices(spec: Spec, duration_s: float) -> list[Slice]:
    """Time slices for the narration length: per segment, or equal shares."""
    if spec.segmented:
        return _slice_segments(spec.texts, spec.visuals, duration_s)
    return _slice_script(spec.script_text.split(), spec.visuals, duration_s)


def _word_times(slices: Sequence[Slice], duration_s: float) -> list[tuple[str, float, float]]:
    """Every word with its even share of its slice: never a transcription."""
    timed: list[tuple[str, float, float]] = []
    for part in slices:
        if not part.words:
            continue
        per_word = (part.end_s - part.start_s) / len(part.words)
        for position, word in enumerate(part.words):
            start = part.start_s + position * per_word
            end = part.end_s if position == len(part.words) - 1 else start + per_word
            timed.append((word, start, end))
    if timed:
        word, start, _end = timed[-1]
        timed[-1] = (word, start, duration_s)
    return timed


def _write_words_json(
    slices: Sequence[Slice], timed: Sequence[tuple[str, float, float]], dest: Path
) -> None:
    """The whisper-shaped words sidecar: segments carrying timed words."""
    per_slice: dict[int, list[tuple[str, float, float]]] = {}
    for word, start, end in timed:
        slot = next(
            index
            for index, part in enumerate(slices)
            if start >= part.start_s and (start < part.end_s or index == len(slices) - 1)
        )
        per_slice.setdefault(slot, []).append((word, start, end))
    segments = []
    for index, part in enumerate(slices):
        words = [
            {"start_s": start, "end_s": end, "word": word, "probability": 1.0}
            for word, start, end in per_slice.get(index, [])
        ]
        text = " ".join(word for word, _s, _e in per_slice.get(index, []))
        segments.append(
            {"start_s": part.start_s, "end_s": part.end_s, "text": text, "words": words}
        )
    dest.write_text(json.dumps({"segments": segments}, ensure_ascii=False) + "\n", encoding="utf-8")


def _write_srt(timed: Sequence[tuple[str, float, float]], dest: Path) -> None:
    """One cue per word, in SRT order."""
    lines = []
    for number, (word, start, end) in enumerate(timed, start=1):
        lines.append(f"{number}\n{_srt_stamp(start)} --> {_srt_stamp(end)}\n{word}\n")
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _reframe_vf() -> str:
    """The center-crop fill to the vertical canvas, mirroring video-ops."""
    return (
        f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
        f"crop={WIDTH}:{HEIGHT},setsar=1,format=yuv420p"
    )


def _narration_duration(spec: Spec) -> float:
    """The narration's decoded duration in seconds; refused when missing."""
    duration = _probe(spec.narration).get("duration_s")
    if duration is None or float(duration) <= 0:
        raise ValueError(f"{spec.narration}: narration has no playable duration")
    return float(duration)


def _segment_clip(visual: Path, seg_s: float, dest: Path) -> None:
    """One 1080x1920 clip of exact length: stills loop, videos loop around."""
    visual = proxy_resolve._require_heavy(visual, visual.parent)
    props = _probe(visual)
    if props.get("duration_s") and props.get("video_codec"):
        loops = max(1, int(seg_s / float(props["duration_s"])) + 1)
        _ffmpeg(
            [
                "-stream_loop",
                str(loops),
                "-i",
                str(visual),
                "-vf",
                _reframe_vf(),
                "-t",
                _num(seg_s),
                "-r",
                str(FPS),
                "-c:v",
                "libx264",
                "-crf",
                str(CRF),
                "-pix_fmt",
                "yuv420p",
                "-an",
                str(dest),
            ]
        )
    else:
        _ffmpeg(
            [
                "-loop",
                "1",
                "-framerate",
                str(FPS),
                "-i",
                str(visual),
                "-vf",
                _reframe_vf(),
                "-t",
                _num(seg_s),
                "-r",
                str(FPS),
                "-c:v",
                "libx264",
                "-crf",
                str(CRF),
                "-pix_fmt",
                "yuv420p",
                "-an",
                str(dest),
            ]
        )


def _concat_master(parts: Sequence[Path], dest: Path) -> None:
    """Join the segment clips with the concat demuxer, stream-copied."""
    listing = dest.with_suffix(".txt")
    listing.write_text("".join(f"file '{part.as_posix()}'\n" for part in parts), encoding="utf-8")
    _ffmpeg(["-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(dest)])


def _duck_ratio(duck_db: float) -> float:
    """The sidechain ratio whose compression drop is about ``duck_db``."""
    return 1.0 / (1.0 - abs(duck_db) / 44.0)


def _final_mux(master: Path, spec: Spec, srt: Path, duration_s: float, dest: Path) -> None:
    """Burn the captions and mix the narration over ducked music, if any."""
    escaped = _escape_subtitles_path(srt)
    # PlayRes pins the style units to video pixels: an SRT carries no
    # resolution, so libass falls back to 384x288 and a MarginV past 288
    # pushes every cue off-canvas with no error.
    style = (
        f"subtitles={escaped}:force_style='Fontsize={FONT_SIZE},MarginV={MARGIN_V},"
        f"PlayResX={WIDTH},PlayResY={HEIGHT}'"
    )
    if spec.music is None:
        _ffmpeg(
            [
                "-i",
                str(master),
                "-i",
                str(spec.narration),
                "-vf",
                style,
                "-map",
                "0:v",
                "-map",
                "1:a",
                "-c:v",
                "libx264",
                "-crf",
                str(CRF),
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-t",
                _num(duration_s),
                "-movflags",
                "+faststart",
                str(dest),
            ]
        )
        return
    ratio = _num(_duck_ratio(spec.duck_db))
    squeeze = (
        "[bed][keyp]sidechaincompress=threshold=0.001"
        f":ratio={ratio}:attack={DUCK_ATTACK_MS}"
        f":release={DUCK_RELEASE_MS}:makeup={DUCK_MAKEUP}[bduck]"
    )
    graph = (
        f"[0:v]{style}[vout];"
        "[1:a]asplit=2[vox][key];[key]apad[keyp];"
        "[2:a]aformat=sample_rates=48000:channel_layouts=stereo[bed];"
        f"{squeeze};"
        "[vox][bduck]amix=inputs=2:normalize=0[mix];"
        f"[mix]alimiter=limit={LIMITER}[aout]"
    )
    _ffmpeg(
        [
            "-i",
            str(master),
            "-i",
            str(spec.narration),
            "-stream_loop",
            "-1",
            "-i",
            str(spec.music),
            "-filter_complex",
            graph,
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-crf",
            str(CRF),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-t",
            _num(duration_s),
            "-movflags",
            "+faststart",
            str(dest),
        ]
    )


def _cover_at(video: Path, duration_s: float, dest: Path) -> None:
    """A cover frame from early in the short."""
    at = min(_COVER_AT_S, duration_s / 2.0)
    _ffmpeg(["-ss", _num(at), "-i", str(video), "-frames:v", "1", str(dest)])


def _write_record(
    spec: Spec, slices: Sequence[Slice], video: Path, cover: Path, srt: Path, words: Path
) -> Path:
    """The ``<name>.facet.json`` record: hashes of script, voice and media."""
    record = {
        "sha256": _sha256_file(video),
        "provenance": {
            "capability": "shorts.render",
            "script_sha256": _sha256_text(spec.script_text),
            "voice_sha256": _sha256_file(spec.narration),
            "media_sha256": [_sha256_file(part.media) for part in slices],
            "music_sha256": _sha256_file(spec.music) if spec.music else None,
        },
        "tool": _tool(),
        "inputs": {
            "script_chars": len(spec.script_text),
            "words": sum(len(part.words) for part in slices),
            "duck_db": spec.duck_db,
        },
        "files": {
            "video": video.name,
            "cover": cover.name,
            "srt": srt.name,
            "words": words.name,
        },
        "created": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    dest = video.with_suffix("").with_suffix(".facet.json")
    dest.write_text(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    return dest


def _render(params: dict[str, Any], out_dir: Path, piece_dir: Path) -> list[dict[str, Any]]:
    """Reframe, concat, duck, caption, burn and record one vertical short."""
    spec = _resolve(params, piece_dir)
    duration_s = _narration_duration(spec)
    slices = _bind_slices(spec, duration_s)
    timed = _word_times(slices, duration_s)
    out_dir.mkdir(parents=True, exist_ok=True)
    srt = out_dir / f"{spec.name}.srt"
    words = out_dir / f"{spec.name}.words.json"
    _write_srt(timed, srt)
    _write_words_json(slices, timed, words)
    with tempfile.TemporaryDirectory(prefix="shorts-") as tmp:
        parts = []
        for index, part in enumerate(slices):
            seg_s = part.end_s - part.start_s
            if seg_s <= 0:
                continue
            clip = Path(tmp) / f"seg-{index:02d}.mp4"
            _segment_clip(part.media, seg_s, clip)
            parts.append(clip)
        if not parts:
            raise ValueError("no slice has a positive duration")
        master = Path(tmp) / "master.mp4"
        _concat_master(parts, master)
        out = out_dir / spec.filename
        out_tmp = Path(tmp) / "captioned.mp4"
        _final_mux(master, spec, srt, duration_s, out_tmp)
        out.write_bytes(out_tmp.read_bytes())
    cover = out_dir / f"{spec.name}.jpg"
    _cover_at(out, duration_s, cover)
    record = _write_record(spec, slices, out, cover, srt, words)
    asset = {
        "file": out.name,
        "name": spec.name,
        "kind": "video",
        "mime": "video/mp4",
        "properties": {
            "width": WIDTH,
            "height": HEIGHT,
            "duration_s": duration_s,
            "fps": FPS,
        },
        "params": {
            "script_chars": len(spec.script_text),
            "words": len(timed),
            "duck_db": spec.duck_db,
            "segments": len(slices),
        },
        "seed": SEED,
        "inputs": [spec.narration.name, *[part.media.name for part in slices]],
        "sidecars": [cover.name, srt.name, words.name, record.name],
    }
    return [asset]


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    """Render the requested narrated vertical short."""
    return {"tool": _tool(), "assets": _render(dict(req.inputs), req.out_dir, req.piece_dir)}


def _piece_visuals(params: Mapping[str, Any], piece_dir: Path) -> list[Path]:
    """The piece's media resolved against the piece dir; empty when unreadable."""
    try:
        pairs = _read_texts(params)
    except ValueError:
        return []
    raws: list[Any] = [raw for _text, raw in pairs if raw is not None]
    if not raws:
        media = params.get("media") or []
        raws = list(media) if isinstance(media, list) else []
    return [_resolve_path(piece_dir, raw) for raw in raws]


def _verify_asset(path: Path, params: Mapping[str, Any], piece_dir: Path) -> dict[str, Any]:
    """Verify one MP4: size, canvas, duration, audio stream, cover, record."""
    size = path.stat().st_size if path.is_file() else 0
    if size <= 0:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"bytes": size},
            "thresholds": {},
            "verifier": "shorts",
        }
    try:
        props = _probe(path)
        narration = _resolve_path(piece_dir, params["narration"])
        src = _probe(narration)
        src_dur = src.get("duration_s")
        if src_dur is None:
            raise ValueError(f"{narration}: no narration duration")
        out_dur = float(props.get("duration_s") or 0.0)
        duration_ok = abs(out_dur - float(src_dur)) <= DURATION_TOL_S
        dims_ok = int(props.get("width") or 0) == WIDTH and int(props.get("height") or 0) == HEIGHT
        audio_ok = bool(props.get("audio_codec"))
        stem = path.with_suffix("")
        cover = stem.with_suffix(".jpg")
        cover_ok = cover.is_file() and cover.stat().st_size > 0
        record_path = path.parent / f"{stem.name}.facet.json"
        record_ok = _record_matches(record_path, path)
        visuals = _piece_visuals(params, piece_dir)
        fichas = proxy_resolve._collect_fichas(visuals)
        for visual in visuals:
            proxy_resolve._require_heavy(visual, piece_dir)
        passed = bool(duration_ok and dims_ok and audio_ok and cover_ok and record_ok)
        metrics: dict[str, Any] = {
            "bytes": size,
            "width": props.get("width"),
            "height": props.get("height"),
            "duration_s": props.get("duration_s"),
            "source_duration_s": src_dur,
            "audio_codec": props.get("audio_codec"),
            "cover": cover_ok,
            "record": record_ok,
            "fichas": fichas,
        }
    except Exception as exc:  # verify reports failure instead of crashing
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"bytes": size, "error": str(exc)},
            "thresholds": {},
            "verifier": "shorts",
        }
    return {
        "file": path.name,
        "passed": passed,
        "metrics": metrics,
        "thresholds": {"duration_tolerance_s": DURATION_TOL_S},
        "verifier": "shorts",
    }


def _record_matches(record_path: Path, video: Path) -> bool:
    """The record exists, carries this branch's tool version and the digest."""
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(record, dict):
        return False
    if record.get("sha256") != _sha256_file(video):
        return False
    tool = record.get("tool")
    return isinstance(tool, dict) and tool == _tool()


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    """Verify every generated asset for the render capability."""
    params = dict(req.inputs)
    return {"assets": [_verify_asset(Path(path), params, req.piece_dir) for path in req.assets]}


def _asset_name(stem: str) -> str:
    """A stem folded into the record's ``[a-z0-9][a-z0-9-]*`` name shape."""
    name = _BAD_NAME.sub("-", stem.lower()).strip("-")
    return name or "short"


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    """Write ``<asset>.preview.json`` for every asset."""
    req.out_dir.mkdir(parents=True, exist_ok=True)
    params = dict(req.inputs)
    entries = []
    for path in req.assets:
        asset = Path(path)
        props = _probe(asset)
        width = int(props.get("width") or WIDTH)
        height = int(props.get("height") or HEIGHT)
        dur = float(props.get("duration_s") or 0.0)
        fps = max(1, round(float(props.get("fps") or FPS)))
        length = max(1, round(dur * fps))
        name = _asset_name(str(params.get("name") or asset.stem))
        data = {
            "preview": 1,
            "kind": "video",
            "summary": f"render · {width}x{height} · {dur:.1f}s @ {fps} fps"[:160],
            "name": name,
            "prompt": f"render video {name}",
            "seed": SEED,
            "width": width,
            "height": height,
            "length": length,
            "fps": fps,
        }
        preview_name = f"{asset.name}.preview.json"
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
        entries.append({"file": asset.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """One doctor check; every failure names what fixes it."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _doctor_imports() -> dict[str, Any]:
    """NumPy, soundfile, Pillow and imageio-ffmpeg import (the runner needs them)."""
    try:
        numpy = _numpy()
        soundfile = _soundfile()
        pil = _pil_image()
        _exe()
    except Exception as exc:
        return _check("imports", False, str(exc), "facet pull shorts")
    return _check(
        "imports",
        True,
        f"numpy {numpy.__version__}, soundfile {soundfile.__version__}, pillow {pil.__version__}",
    )


def _sine_wav(dest: Path, seconds: float = 2.0) -> None:
    """A 2 s 440 Hz sine with a slow tremolo, standing in for narration."""
    np = _numpy()
    soundfile = _soundfile()
    rate = SAMPLE_RATE
    times = np.arange(int(seconds * rate)) / rate
    envelope = 0.5 + 0.5 * np.sin(2 * np.pi * 2 * times)
    tone = (0.5 * envelope * np.sin(2 * np.pi * 440 * times)).astype(np.float32)
    soundfile.write(str(dest), tone, rate)


def _testsrc_png(dest: Path) -> None:
    """A small synthetic still, standing in for fetched stock media."""
    _ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x240:rate=30:duration=1",
            "-frames:v",
            "1",
            str(dest),
        ]
    )


def _doctor_render() -> dict[str, Any]:
    """A 2 s synthetic short renders and verifies (full only)."""
    try:
        with tempfile.TemporaryDirectory(prefix="shorts-doctor-") as folder:
            tmp = Path(folder)
            wav = tmp / "voice.wav"
            _sine_wav(wav)
            still = tmp / "still.png"
            _testsrc_png(still)
            piece = tmp / "piece"
            piece.mkdir()
            (piece / "voice.wav").write_bytes(wav.read_bytes())
            (piece / "still.png").write_bytes(still.read_bytes())
            out = tmp / "out"
            out.mkdir()
            params = {
                "script": "hello bright world of vertical shorts",
                "narration": "voice.wav",
                "media": ["still.png"],
                "name": "doctor",
            }
            assets = _render(params, out, piece)
            entry = _verify_asset(out / assets[0]["file"], params, piece)
    except Exception as exc:
        return _check("render", False, str(exc), "facet pull shorts")
    if not entry["passed"]:
        return _check(
            "render",
            False,
            f"2 s synthetic short failed verify: {entry['metrics']}",
            "facet pull shorts",
        )
    return _check("render", True, "2 s synthetic short verified")


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    """Run quick or full environment checks."""
    checks = [_doctor_imports()]
    if req.depth == "full":
        checks.append(_doctor_render())
    return {"checks": checks}


runner.main()
