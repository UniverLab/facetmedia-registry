"""Pure highlights tests: scoring, cited picks, bounds, and refusals.

Pinned on ``packages/video-ops/examples/highlights.words.json``: five
segments scoring 3.0 (45–49 s), 2.0 (20–30 s), 1.8 (120–130 s), and a 0.5
tie (0–8 s before 70–90 s). Every expected timestamp below is a word
boundary of that fixture or an exact clamp of one; changing the scoring
formula, the snap rule, or the input bounds breaks these tests.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "video-ops"
WORDS_JSON = PACKAGE / "examples" / "highlights.words.json"


def _load(name: str, path: Path):  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_highlights():  # type: ignore[no-untyped-def]
    """Load ``highlights.py`` against the repo ``lib/snapwords.py``.

    The ``facet_lib`` stub lives in ``sys.modules`` only while the module
    executes: leaving it behind breaks later test files that resolve their
    own ``facet_lib`` members (e.g. voicestudio's ``textnorm``).
    """
    saved = {key: sys.modules.get(key) for key in ("facet_lib", "facet_lib.snapwords")}
    try:
        snapwords = _load("facet_lib.snapwords", ROOT / "lib" / "snapwords.py")
        package = types.ModuleType("facet_lib")
        package.snapwords = snapwords  # type: ignore[attr-defined]
        sys.modules["facet_lib"] = package
        sys.modules["facet_lib.snapwords"] = snapwords
        return _load("video_ops_highlights", PACKAGE / "highlights.py")
    finally:
        for key, old in saved.items():
            if old is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = old


highlights = _load_highlights()

WORDS, SEGMENTS = highlights.load_transcript(WORDS_JSON)
MIN_S = 15.0
MAX_S = 60.0
SHRUNK_START_S = 45.8
SHRUNK_END_S = 47.52


def test_score_segments_ranks_density_then_start() -> None:
    scored = highlights.score_segments(SEGMENTS)
    assert [(item["score"], item["start_s"]) for item in scored] == [
        (3.0, 45.0),
        (2.0, 20.0),
        (1.8, 120.0),
        (0.5, 0.0),
        (0.5, 70.0),
    ]


def test_pick_clips_cites_exact_word_boundaries() -> None:
    clips = highlights.pick_clips(WORDS, SEGMENTS, 2, MIN_S, MAX_S)
    assert clips == [
        {
            "title": "the quick brown fox jumps over the",
            "start_s": 17.5,
            "end_s": 32.5,
            "score": 2.0,
        },
        {
            "title": "breaking news today markets rally hard on",
            "start_s": 39.5,
            "end_s": 54.5,
            "score": 3.0,
        },
    ]


def test_pick_clips_never_overlaps() -> None:
    clips = highlights.pick_clips(WORDS, SEGMENTS, 3, MIN_S, MAX_S)
    assert [clip["title"] for clip in clips] == [
        "the quick brown fox jumps over the",
        "breaking news today markets rally hard on",
        "thanks for watching remember to subscribe and",
    ]
    third = clips[2]
    assert (third["start_s"], third["end_s"]) == (114.0, 129.0)
    for index in range(len(clips) - 1):
        assert clips[index]["end_s"] <= clips[index + 1]["start_s"]


def test_pick_clips_respects_min_and_max() -> None:
    clips = highlights.pick_clips(WORDS, SEGMENTS, 2, MIN_S, MAX_S)
    for clip in clips:
        duration_s = clip["end_s"] - clip["start_s"]
        assert MIN_S <= duration_s <= MAX_S
    shrunk = highlights.pick_clips(WORDS, SEGMENTS, 1, 1.0, 2.0)
    assert shrunk == [
        {
            "title": "breaking news today markets rally hard on",
            "start_s": SHRUNK_START_S,
            "end_s": SHRUNK_END_S,
            "score": 3.0,
        }
    ]


def test_clip_title_keeps_first_seven_words() -> None:
    assert highlights.clip_title(SEGMENTS[1]["text"]) == "the quick brown fox jumps over the"
    assert highlights.clip_title("  hello   world  ") == "hello world"


def test_pick_clips_refuses_bad_bounds() -> None:
    with pytest.raises(ValueError, match="highlights:"):
        highlights.pick_clips(WORDS, SEGMENTS, 0, MIN_S, MAX_S)
    with pytest.raises(ValueError, match="highlights:"):
        highlights.pick_clips(WORDS, SEGMENTS, 2, 60.0, 15.0)


def test_load_transcript_refuses_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="highlights: no transcript"):
        highlights.load_transcript(tmp_path / "missing.json")


def test_prepare_builds_records_and_sidecar_doc() -> None:
    params = {"count": 1, "min-duration-s": 1.0, "max-duration-s": 2.0, "crf": 23}
    records, doc = highlights.prepare(params, "demo", "long.mp4", WORDS_JSON)
    assert [record["file"] for record in records] == ["demo-h1.mp4"]
    assert records[0]["resolved"]["start-s"] == SHRUNK_START_S
    assert records[0]["resolved"]["end-s"] == SHRUNK_END_S
    assert doc["count"] == 1
    assert doc["transcript"] == str(WORDS_JSON)
    assert doc["clips"][0]["file"] == "demo-h1.mp4"


def test_pick_clips_never_leaves_a_short_transcript() -> None:
    words = [
        {"start_s": 10.0, "end_s": 11.0},
        {"start_s": 11.0, "end_s": 12.0},
        {"start_s": 12.0, "end_s": 13.0},
        {"start_s": 13.0, "end_s": 14.0},
    ]
    segments = [
        {"start_s": 10.0, "end_s": 14.0, "text": "one two three four", "words": words},
    ]
    (clip,) = highlights.pick_clips(words, segments, 1, 60.0, 120.0)
    assert (clip["start_s"], clip["end_s"]) == (10.0, 14.0)


def test_pick_clips_stays_disjoint_after_expansion() -> None:
    clips = highlights.pick_clips(WORDS, SEGMENTS, 3, 60.0, 120.0)
    assert clips
    first_s = min(word["start_s"] for word in WORDS)
    last_s = max(word["end_s"] for word in WORDS)
    for clip in clips:
        assert first_s <= clip["start_s"] < clip["end_s"] <= last_s
    for index in range(len(clips) - 1):
        assert clips[index]["end_s"] <= clips[index + 1]["start_s"]


def test_load_transcript_refuses_a_wordless_sidecar(tmp_path: Path) -> None:
    sidecar = tmp_path / "empty.json"
    sidecar.write_text('{"segments": []}', encoding="utf-8")
    with pytest.raises(ValueError, match="highlights:"):
        highlights.load_transcript(sidecar)
