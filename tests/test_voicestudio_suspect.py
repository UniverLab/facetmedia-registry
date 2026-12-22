"""The second listener: a word both transcribers miss is suspect.

Unit tests drive ``suspect.py`` directly over the registry's own
``lib/textnorm.py`` (no model, no download); the run tests fake both
transcribers through the same stub backend as the cycle suite, so the
medium model is never fetched. Each stub transcript pop is one listener's
hearing, so every attempt lists the small hearing before the medium one.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from test_voicestudio_cache import _write_tone_wav
from test_voicestudio_cycle import (
    CLONE_ID,
    CLONE_PROFILES,
    RATE_HZ,
    REGEN_ATTEMPTS,
    RETRY_SEED,
    TEXT,
    _backend,
    _fake_audio,
    _import_runner,
    _Piece,
    _read_lines,
    _request,
    _run_cycle,
    _run_piece,
    _stub_dir,
)

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "voicestudio"

#: A short clip text whose stub duration passes the length gate.
SHORT_TEXT = "El gato negro duerme en la casa grande"
#: Both listeners miss ``gato``: small hears ``perro``, medium hears ``pato``.
SHORT_SMALL = "El perro negro duerme en la casa grande"
SHORT_MEDIUM = "El pato negro duerme en la casa grande"
#: One TEXT word changed per listener: small hears ``prisa``, medium ``calma``.
TEXT_SMALL = "En 2026 revisamos la hipótesis con prisa."
TEXT_MEDIUM = "En 2026 revisamos la hipótesis con calma."
#: The clip's last word, missed by both listeners above.
SUSPECT_WORD = "cuidado"
SUSPECT_POSITION = 9


def _load_suspect(monkeypatch: pytest.MonkeyPatch) -> Any:
    """``suspect.py`` over the registry's textnorm, injected, then undone."""
    textnorm_spec = importlib.util.spec_from_file_location(
        "facet_lib.textnorm", ROOT / "lib" / "textnorm.py"
    )
    assert textnorm_spec is not None and textnorm_spec.loader is not None
    textnorm = importlib.util.module_from_spec(textnorm_spec)
    textnorm_spec.loader.exec_module(textnorm)
    package = ModuleType("facet_lib")
    package.textnorm = textnorm  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "facet_lib", package)
    monkeypatch.setitem(sys.modules, "facet_lib.textnorm", textnorm)
    spec = importlib.util.spec_from_file_location(
        "voicestudio_suspect_unit", PACKAGE / "suspect.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("word", "folded"),
    [
        ("hipótesis", "ipotesis"),
        ("lluvia", "yubia"),
        ("cena", "sena"),
        ("casa", "casa"),
        ("chico", "chico"),
        ("hola", "ola"),
        ("Heurística", "euristica"),
        ("zancudo", "sancudo"),
        ("vaca", "baca"),
        ("caza", "casa"),
        ("muellemente", "mueyemente"),
        ("5", "sinco"),
        ("10", "dies"),
    ],
)
def test_fold_word_matches_latin_american_hearing(
    monkeypatch: pytest.MonkeyPatch, word: str, folded: str
) -> None:
    """Accents off, sound-alike spellings equal, digits spelled, repeats cut."""
    assert _load_suspect(monkeypatch).fold_word(word) == folded


def test_misses_ignores_a_split_word_heard_whole(monkeypatch: pytest.MonkeyPatch) -> None:
    """``muelle mente`` against ``muellemente`` joins equal: no miss."""
    assert _load_suspect(monkeypatch).misses(["muelle", "mente"], ["muellemente"]) == []


def test_misses_names_the_word_and_what_was_heard(monkeypatch: pytest.MonkeyPatch) -> None:
    """An unmatched text word carries its position and the heard run."""
    assert _load_suspect(monkeypatch).misses(["el", "gato", "negro"], ["el", "perro", "negro"]) == [
        {"word": "gato", "position": 2, "heard": "perro"}
    ]


def test_misses_reports_nothing_heard(monkeypatch: pytest.MonkeyPatch) -> None:
    """A dropped word hears ``(nada)``."""
    assert _load_suspect(monkeypatch).misses(["el", "gato", "negro"], ["el", "negro"]) == [
        {"word": "gato", "position": 2, "heard": "(nada)"}
    ]


def test_a_word_missed_by_both_listeners_is_suspect(monkeypatch: pytest.MonkeyPatch) -> None:
    """The entry names the word, its 1-based position and each hearing."""
    assert _load_suspect(monkeypatch).suspect_words(
        SHORT_TEXT, SHORT_SMALL, SHORT_MEDIUM, [], "es"
    ) == [{"word": "gato", "position": 2, "small": "perro", "medium": "pato"}]


def test_a_word_missed_by_only_one_listener_is_not_suspect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Medium hears the text: small's miss alone fails nothing."""
    assert (
        _load_suspect(monkeypatch).suspect_words(SHORT_TEXT, SHORT_SMALL, SHORT_TEXT, [], "es")
        == []
    )


def test_an_accepted_word_is_not_suspect(monkeypatch: pytest.MonkeyPatch) -> None:
    """A word the person already heard and accepted stays out."""
    assert (
        _load_suspect(monkeypatch).suspect_words(
            SHORT_TEXT, SHORT_SMALL, SHORT_MEDIUM, ["gato"], "es"
        )
        == []
    )


def test_a_word_heard_identically_by_both_listeners_is_not_suspect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``caza`` folds to ``casa`` for both: agreement is not suspicion."""
    assert (
        _load_suspect(monkeypatch).suspect_words(
            "La casa verde", "La caza verde", "La caza verde", [], "es"
        )
        == []
    )


def test_a_repaired_word_passes_which_is_the_documented_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both listeners repair «nijilismo» to «nihilismo»: the pass is no proof."""
    assert (
        _load_suspect(monkeypatch).suspect_words(
            "Hablamos de nihilismo", "Hablamos de nihilismo", "Hablamos de nihilismo", [], "es"
        )
        == []
    )


@pytest.mark.parametrize("heard", ["Tengo cinco soles", "Tengo 5 soles"])
def test_a_digit_and_its_word_match(monkeypatch: pytest.MonkeyPatch, heard: str) -> None:
    """A lone digit folds to its Spanish word, either side of the hearing."""
    other = "Tengo 5 soles" if heard != "Tengo 5 soles" else "Tengo cinco soles"
    assert _load_suspect(monkeypatch).suspect_words("Tengo 5 soles", heard, other, [], "es") == []


def test_the_reason_names_the_word_and_each_hearing(monkeypatch: pytest.MonkeyPatch) -> None:
    """The failure reason carries the word, its position and both hearings."""
    miss = {"word": "gato", "position": 2, "small": "perro", "medium": "pato"}
    assert (
        _load_suspect(monkeypatch).reason(miss)
        == "suspect word «gato» (word 2): small heard «perro», medium heard «pato»"
    )


def test_accepted_words_defaults_to_empty_and_rejects_non_strings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The runner reads accepted-words once per piece, defaulting to empty."""
    module = _import_runner(monkeypatch, tmp_path)
    params = {
        "model": "voxcpm2",
        "voice": "narradora",
        "clip": [{"name": "intro", "text": SHORT_TEXT, "seed": 7}],
    }
    assert module._clips(dict(params))[0]["accepted"] == []
    params["accepted-words"] = ["gato"]
    assert module._clips(dict(params))[0]["accepted"] == ["gato"]
    with pytest.raises(ValueError, match="accepted-words"):
        module._clips({**params, "accepted-words": "gato"})
    with pytest.raises(ValueError, match="accepted-words"):
        module._clips({**params, "accepted-words": ["gato", 7]})


class _Hears:
    """One stub listener: every transcription hears the same text."""

    def __init__(self, text: str) -> None:
        self.text = text

    def transcribe(
        self, _path: str, language: str, beam_size: int, vad_filter: bool
    ) -> tuple[Any, Any]:
        return [SimpleNamespace(text=self.text)], {"language": language}


def _verify_in_process(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, small_heard: str, medium_heard: str
) -> dict[str, Any]:
    """One ``_verify_clip`` over a tone WAV of the text's expected duration."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_audio", _fake_audio)
    clip = module._clips(
        {
            "model": "voxcpm2",
            "voice": "narradora",
            "clip": [{"name": "intro", "text": SHORT_TEXT, "seed": 7}],
        }
    )[0]
    wav_path = tmp_path / "intro.wav"
    frames = int(len(SHORT_TEXT) / 15.5 * RATE_HZ)
    _write_tone_wav(wav_path, frames)
    return module._verify_clip(_Hears(small_heard), _Hears(medium_heard), wav_path, clip)


def test_verify_fails_a_word_missed_by_both_listeners(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The verify verb reports the suspect word and fails the clip."""
    verdict = _verify_in_process(monkeypatch, tmp_path, SHORT_SMALL, SHORT_MEDIUM)
    assert verdict["passed"] is False
    assert verdict["metrics"]["transcript"] == SHORT_SMALL
    assert verdict["metrics"]["suspect_words"] == [
        {"word": "gato", "position": 2, "small": "perro", "medium": "pato"}
    ]


def test_verify_passes_a_clean_clip_with_empty_suspects(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Both listeners hear the text: passed, and ``suspect_words`` is empty."""
    verdict = _verify_in_process(monkeypatch, tmp_path, SHORT_TEXT, SHORT_TEXT)
    assert verdict["passed"] is True
    assert verdict["metrics"]["suspect_words"] == []


def test_a_clone_clip_with_a_suspect_word_fails_after_one_attempt(
    tmp_path: Path,
) -> None:
    """Cosyvoice ignores seeds: one synthesis, and the run names the word."""
    done = _run_piece(
        tmp_path,
        ["ready"],
        [TEXT_SMALL, TEXT_MEDIUM],
        piece=_Piece(
            model="cosyvoice",
            capability="voicestudio.clone",
            voice=CLONE_ID,
            profiles=CLONE_PROFILES,
        ),
    )
    output = done.stdout + done.stderr
    assert done.returncode != 0
    assert f"suspect word «{SUSPECT_WORD}» (word {SUSPECT_POSITION})" in output
    assert "small heard «prisa»" in output
    assert "medium heard «calma»" in output
    assert len(_read_lines(tmp_path / "stub-logs" / "bodies.jsonl")) == 1


def test_a_speak_clip_with_a_suspect_word_is_regenerated_with_seed_plus_one(
    tmp_path: Path,
) -> None:
    """The suspect reason prints, the retry hears cleanly and the record is clean."""
    result, stdout = _run_cycle(tmp_path, ["ready"], [TEXT_SMALL, TEXT_MEDIUM, TEXT, TEXT])
    asset = result["assets"][0]
    assert asset["seed"] == RETRY_SEED
    assert asset["properties"]["attempts"] == REGEN_ATTEMPTS
    assert "REGENERATE intro" in stdout
    assert f"suspect word «{SUSPECT_WORD}» (word {SUSPECT_POSITION})" in stdout
    assert asset["properties"]["transcript"] == TEXT
    assert asset["properties"]["wer"] == 0.0
    assert asset["properties"]["suspect_words"] == []


#: A clean third clip for the batch test, inside the canned clip's duration band.
OUT_TEXT = "La casa verde brilla bajo el sol templado"
#: A 21-word text where one omitted ``y`` keeps the word error under the cap.
WARN_TEXT = (
    "El gato y el perro negro duermen en la casa grande junto al río "
    "cada noche tranquila sin hacer ruido alguno"
)
WARN_HEARD = WARN_TEXT.replace(" y ", " ")
WARN_REPLACED = WARN_TEXT.replace(" y ", " con ")


def _run_clone_batch(
    tmp_path: Path, names_texts: list[tuple[str, str]], heard: list[str]
) -> subprocess.CompletedProcess[str]:
    """One multi-clip `voicestudio.clone` run against the stub backend."""
    out = tmp_path / "out"
    out.mkdir()
    piece = tmp_path / "piece"
    piece.mkdir()
    models = {
        "faster-whisper-small-verify": piece / "faster-whisper-small",
        "faster-whisper-medium-verify": piece / "faster-whisper-medium",
    }
    for path in models.values():
        path.mkdir()
    inputs = {
        "voice": CLONE_ID,
        "model": "cosyvoice",
        "language": "es",
        "clip": [{"name": name, "text": text} for name, text in names_texts],
    }
    request = _request(out, models, inputs, "voicestudio.clone")
    (tmp_path / "run-request.json").write_text(json.dumps(request), encoding="utf-8")
    result_path = tmp_path / "run-result.json"
    stub_dir = _stub_dir(tmp_path)
    calls = tmp_path / "whisper-calls.jsonl"
    calls.touch()
    process, url, _files = _backend(tmp_path, ["ready"], "", CLONE_PROFILES)
    try:
        env = {
            **os.environ,
            "PYTHONPATH": str(stub_dir),
            "FACET_SERVER_URL": url,
            "STUB_CALLS": str(calls),
            "STUB_HEARD": json.dumps(heard),
            "FACET_HOME": str(tmp_path / "facet-home"),
        }
        return subprocess.run(
            [
                sys.executable,
                str(PACKAGE / "runner.py"),
                "run",
                "--input",
                str(tmp_path / "run-request.json"),
                "--result",
                str(result_path),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    finally:
        process.terminate()
        process.wait(timeout=10)


def _verify_text(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str, small: str, medium: str
) -> dict[str, Any]:
    """One ``_verify_clip`` over a tone WAV sized to the text's duration."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_audio", _fake_audio)
    clip = module._clips(
        {
            "model": "voxcpm2",
            "voice": "narradora",
            "clip": [{"name": "intro", "text": text, "seed": 7}],
        }
    )[0]
    wav_path = tmp_path / "intro.wav"
    _write_tone_wav(wav_path, int(len(text) / 15.5 * RATE_HZ))
    return module._verify_clip(_Hears(small), _Hears(medium), wav_path, clip)


def test_a_clone_batch_finishes_when_the_middle_clip_is_suspect(tmp_path: Path) -> None:
    """Every clip is judged: the others are delivered, the take is kept, one error."""
    names = [("clip-one", TEXT), ("clip-mid", SHORT_TEXT), ("clip-out", OUT_TEXT)]
    done = _run_clone_batch(
        tmp_path,
        names,
        [TEXT, TEXT, SHORT_SMALL, SHORT_MEDIUM, OUT_TEXT, OUT_TEXT],
    )
    output = done.stdout + done.stderr
    assert done.returncode != 0
    assert "clip-mid" in output
    assert "suspect word «gato» (word 2)" in output
    assert "small heard «perro»" in output
    assert "medium heard «pato»" in output
    assert "clip-mid.suspect.wav" in output
    out = tmp_path / "out"
    assert (out / "clip-one.wav").is_file()
    assert (out / "clip-out.wav").is_file()
    assert not (out / "clip-mid.wav").exists()
    assert (out / "clip-mid.suspect.wav").is_file()
    assert len(_read_lines(tmp_path / "stub-logs" / "bodies.jsonl")) == len(names)
    detail = json.loads(
        next(line for line in output.splitlines() if line.startswith("DETAIL ")).removeprefix(
            "DETAIL "
        )
    )
    delivered = detail["delivered"]
    assert [record["name"] for record in delivered] == ["clip-one", "clip-out"]
    for record in delivered:
        assert record["file"] == f"{record['name']}.wav"
        assert record["kind"] == "audio"
        assert record["mime"] == "audio/wav"
        assert (out / record["file"]).is_file()
        assert "suspect_words" in record["properties"]
        assert "warnings" in record["properties"]
        assert "transcript" in record["properties"]
        assert "wer" in record["properties"]
    (failure,) = detail["failures"]
    assert failure["clip"] == "clip-mid"
    assert [word["word"] for word in failure["words"]] == ["gato"]
    assert failure["kept"].endswith("clip-mid.suspect.wav")


def test_split_misses_warns_only_on_an_omitted_unstressed_word(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An omitted function word warns; a replaced one or a content word suspects."""
    module = _load_suspect(monkeypatch)
    omitted = {"word": "y", "position": 3, "small": "(nada)", "medium": "(nada)"}
    replaced = {"word": "y", "position": 3, "small": "con", "medium": "con"}
    content = {"word": "gato", "position": 2, "small": "(nada)", "medium": "(nada)"}
    assert module.split_misses([omitted], "es") == ([], [omitted])
    assert module.split_misses([replaced], "es") == ([replaced], [])
    assert module.split_misses([content], "es") == ([content], [])
    assert module.split_misses([omitted], "xx") == ([omitted], [])


def test_an_omitted_unstressed_word_passes_with_a_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Both listeners drop ``y`` hearing nothing: the clip passes and lists it."""
    verdict = _verify_text(monkeypatch, tmp_path, WARN_TEXT, WARN_HEARD, WARN_HEARD)
    assert verdict["passed"] is True
    assert verdict["metrics"]["suspect_words"] == []
    assert verdict["metrics"]["warnings"] == [
        {"word": "y", "position": 3, "small": "(nada)", "medium": "(nada)"}
    ]


def test_a_replaced_unstressed_word_still_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``y`` heard as ``con`` by both is no warning: the clip fails."""
    verdict = _verify_text(monkeypatch, tmp_path, WARN_TEXT, WARN_REPLACED, WARN_REPLACED)
    assert verdict["passed"] is False
    assert "y" in [word["word"] for word in verdict["metrics"]["suspect_words"]]
    assert verdict["metrics"]["warnings"] == []


def test_an_omitted_content_word_still_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Both listeners drop ``gato`` hearing nothing: still suspect, still failing."""
    dropped = "El negro duerme en la casa grande"
    verdict = _verify_text(monkeypatch, tmp_path, SHORT_TEXT, dropped, dropped)
    assert verdict["passed"] is False
    assert [word["word"] for word in verdict["metrics"]["suspect_words"]] == ["gato"]
    assert verdict["metrics"]["warnings"] == []
