"""Pure voicecorpus rules: selection, joining, splitting, render, manifest."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "voicecorpus"))

import corpus  # noqa: E402

JOINED_END_S = 4.0
TWO_RUNS = 2
FADE_EPS = 1e-3
TWO_CLIPS = 2


def _seg(start: float, end: float, text: str = "hello") -> corpus.Segment:
    return corpus.Segment(start_s=start, end_s=end, text=text)


def test_load_segments_from_whisper_sidecar(tmp_path: Path) -> None:
    sidecar = {
        "segments": [
            {"start_s": 1.0, "end_s": 2.5, "text": " hi "},
            {"start_s": 0.0, "end_s": 0.8, "text": "yo"},
        ]
    }
    path = tmp_path / "t.json"
    path.write_text(json.dumps(sidecar), encoding="utf-8")
    segs = corpus.load_segments(path)
    assert [(s.start_s, s.end_s, s.text) for s in segs] == [(0.0, 0.8, "yo"), (1.0, 2.5, "hi")]


def test_load_segments_rejects_missing_segments(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(corpus.CorpusError, match="no segments"):
        corpus.load_segments(path)


def test_validate_bounds_rejects_inverted_window() -> None:
    with pytest.raises(corpus.CorpusError, match="min-seconds.*above.*max-seconds"):
        corpus.validate_bounds(10, 7)


def test_validate_reference_duration() -> None:
    corpus.validate_reference_duration(7.0)
    corpus.validate_reference_duration(30.0)
    with pytest.raises(corpus.CorpusError, match="7 to 30"):
        corpus.validate_reference_duration(6.9)
    with pytest.raises(corpus.CorpusError, match="7 to 30"):
        corpus.validate_reference_duration(30.1)


def test_select_and_group_keeps_similar_joins_and_drops_short() -> None:
    segments = [
        _seg(0.0, 2.0, "a"),  # kept
        _seg(2.3, 4.0, "b"),  # kept, gap 0.3 -> joins
        _seg(10.0, 11.2, "c"),  # kept but too short as run
        _seg(20.0, 21.5, "d"),  # below threshold
    ]
    sims = [0.9, 0.8, 0.7, 0.2]
    runs = corpus.select_and_group(segments, sims, threshold=0.55, min_seconds=3, max_seconds=30)
    assert len(runs) == 1
    assert runs[0].start_s == 0.0
    assert runs[0].end_s == JOINED_END_S
    assert runs[0].text == "a b"
    assert math.isclose(runs[0].similarity, 0.85)


def test_select_and_group_drops_segments_shorter_than_one_second() -> None:
    segments = [_seg(0.0, 0.8, "tiny"), _seg(1.0, 9.0, "ok")]
    sims = [0.99, 0.9]
    runs = corpus.select_and_group(segments, sims, threshold=0.5, min_seconds=7, max_seconds=30)
    assert len(runs) == 1
    assert runs[0].segments[0].text == "ok"


def test_select_and_group_splits_long_run_at_last_fitting_boundary() -> None:
    segments = [
        _seg(0.0, 10.0, "a"),
        _seg(10.1, 20.0, "b"),
        _seg(20.1, 30.0, "c"),
        _seg(30.1, 40.0, "d"),
    ]
    sims = [0.9, 0.9, 0.9, 0.9]
    runs = corpus.select_and_group(segments, sims, threshold=0.5, min_seconds=7, max_seconds=30)
    assert len(runs) == TWO_RUNS
    assert math.isclose(runs[0].start_s, 0.0)
    assert math.isclose(runs[0].end_s, 30.0)
    assert math.isclose(runs[1].start_s, 30.1)
    assert math.isclose(runs[1].end_s, 40.0)


def test_select_and_group_does_not_join_when_gap_exceeds_limit() -> None:
    segments = [_seg(0.0, 8.0, "a"), _seg(8.7, 16.0, "b")]
    sims = [0.9, 0.9]
    runs = corpus.select_and_group(segments, sims, threshold=0.5, min_seconds=7, max_seconds=30)
    assert len(runs) == TWO_RUNS


def test_cosine_similarity() -> None:
    a = numpy.array([1.0, 0.0, 0.0])
    b = numpy.array([1.0, 0.0, 0.0])
    c = numpy.array([0.0, 1.0, 0.0])
    assert math.isclose(corpus.cosine_similarity(a, b), 1.0)
    assert math.isclose(corpus.cosine_similarity(a, c), 0.0)
    assert corpus.cosine_similarity(numpy.zeros(3), a) == 0.0


def test_render_clip_rate_fade_and_peak() -> None:
    rate = 16000
    t = numpy.linspace(0, 1, rate, endpoint=False)
    samples = 0.5 * numpy.sin(2 * math.pi * 440 * t)
    rendered = corpus.render_clip(samples, rate)
    assert rendered.size == corpus.OUT_RATE_HZ
    # 10ms fade: first sample should be near zero
    assert abs(float(rendered[0])) < FADE_EPS
    assert abs(float(rendered[-1])) < FADE_EPS
    peak_dbfs = corpus.wav_peak_dbfs(rendered)
    assert math.isclose(peak_dbfs, corpus.TARGET_PEAK_DBFS, abs_tol=0.2)


def test_build_corpus_json_warns_under_60s() -> None:
    clips = [{"file": "a.wav", "seconds": 10.0}, {"file": "b.wav", "seconds": 20.0}]
    data = corpus.build_corpus_json(clips, 0.55, 7, 30, 5, 3)
    assert data["total_clips"] == TWO_CLIPS
    assert math.isclose(data["total_seconds"], 30.0)
    assert len(data["warnings"]) == 1
    assert "60 s" in data["warnings"][0]


def test_build_corpus_json_no_warning_at_60s() -> None:
    clips = [{"file": "a.wav", "seconds": 30.0}, {"file": "b.wav", "seconds": 30.0}]
    data = corpus.build_corpus_json(clips, 0.55, 7, 30, 5, 3)
    assert data["warnings"] == []
