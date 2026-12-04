"""The shared ``snapwords`` module: snapping a cut to whisper's timed words.

The plan's rule, pinned on the committed fixture (words at 0.06–0.40,
0.55–1.05, 1.10–1.50 and 3.00–3.40 s) with the default 0.08 s margin:
a start snaps back to the first word ending after it, an end snaps forward to
the last word starting before it, and a time in a silence longer than the
margin keeps its value. Two sidecar files that are not whisper transcripts and
a cut that snaps empty are refused. Stdlib only.
"""

from __future__ import annotations

import importlib.util
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SNAP = ROOT / "tests" / "fixtures" / "snap"
MARGIN = 0.08
SPEC = importlib.util.spec_from_file_location("snapwords", ROOT / "lib" / "snapwords.py")
assert SPEC is not None and SPEC.loader is not None
snapwords = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(snapwords)
WORDS = snapwords.load_words(SNAP / "words.json")


def _manifest(package: str, capability: str) -> dict[str, object]:
    data = tomllib.loads((ROOT / "packages" / package / "package.toml").read_text(encoding="utf-8"))
    return data["capabilities"][capability]["inputs"]


def test_load_words_keeps_every_timed_word_sorted() -> None:
    assert [word["start_s"] for word in WORDS] == [0.06, 0.55, 1.1, 3.0]


@pytest.mark.parametrize(
    ("start_s", "expected"),
    [(0.62, 0.47), (0.03, 0.0), (2.0, 2.0)],
)
def test_a_start_inside_a_word_snaps_back_and_silence_keeps(
    start_s: float, expected: float
) -> None:
    snapped, _end = snapwords.snap_times(start_s, None, WORDS, MARGIN)
    assert snapped == expected


@pytest.mark.parametrize(
    ("end_s", "expected"),
    [(0.90, 1.13), (1.10, 1.13), (2.0, 2.0)],
)
def test_an_end_inside_a_word_snaps_forward_and_silence_keeps(
    end_s: float, expected: float
) -> None:
    _start, snapped = snapwords.snap_times(None, end_s, WORDS, MARGIN)
    assert snapped == expected


def test_both_times_snap_when_the_cut_straddles_words() -> None:
    assert snapwords.snap_times(0.62, 0.90, WORDS, MARGIN) == (0.47, 1.13)


def test_a_time_in_a_long_silence_keeps_its_value() -> None:
    """2.0 s sits between "metros" (ends 1.5) and "again" (starts 3.0): no snap."""
    assert snapwords.snap_times(2.0, 2.4, WORDS, MARGIN) == (2.0, 2.4)


def test_a_cut_that_snaps_empty_is_refused() -> None:
    with pytest.raises(ValueError, match="empty"):
        snapwords.snap_times(2.0, 1.6, WORDS, MARGIN)


def test_no_cut_time_at_all_is_refused() -> None:
    with pytest.raises(ValueError, match="needs start-s or end-s"):
        snapwords.snap_times(None, None, WORDS, MARGIN)


def test_a_sidecar_without_word_timings_is_refused() -> None:
    with pytest.raises(ValueError, match="no word timings"):
        snapwords.load_words(SNAP / "no-words.json")


def test_a_json_that_is_not_a_sidecar_is_refused() -> None:
    with pytest.raises(ValueError, match="not a whisper sidecar"):
        snapwords.load_words(SNAP / "not-a-sidecar.json")


@pytest.mark.parametrize(
    ("package", "capability"),
    [("ffmpeg", "convert"), ("video-ops", "transcode")],
)
def test_the_manifest_declares_both_inputs(package: str, capability: str) -> None:
    inputs = _manifest(package, capability)
    snap = inputs["snap-words"]
    assert snap["type"] == "path"
    assert "required" not in snap, "snap-words must stay optional"
    margin = inputs["snap-margin-s"]
    assert margin["type"] == "number"
    assert margin["default"] == MARGIN
    assert (margin["min"], margin["max"]) == (0, 0.5)
    assert margin["description"] == (
        "With a transcript the cut times move to word boundaries plus this margin."
    )
