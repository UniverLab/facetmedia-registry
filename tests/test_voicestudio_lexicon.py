"""The pronunciation lexicon: entries rewrite clip text before synthesis.

The runner reads the voice's ``lexicon/<voice>.toml`` in ``_clips`` (before
any readiness wait, so a refusal spends no GPU) and replaces each clip's
text with the phonetic spelling. The tests run in-process over the stub SDK
like the cycle tests (no model, no backend) except the two marked
subprocess ones, which run the runner against the stub backend and read the
recorded POST bodies. ``LEXICON_DIR`` is monkeypatched to a scratch dir, so
only the subprocess tests touch the shipped ``narradora.toml`` seed.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from facet_registry import facet_capability
from facetmedia.schema import validate
from test_voicestudio_cycle import (
    PACKAGE,
    SEED,
    _backend,
    _import_runner,
    _read_lines,
    _request,
    _result,
    _stub_dir,
)

#: Three hard words and the spelling the voice should say.
ENTRIES = {"LaTeX": "latej", "facetMedia": "faset media", "backend": "bakend"}
TEXT = "Exportamos de LaTeX a facetMedia con el backend."
PHONETIC = "Exportamos de latej a faset media con el bakend."
MISSING_WORD = "palabra-que-no-existe"


def _write_lexicon(folder: Path, voice: str, entries: dict[str, str]) -> None:
    """One voice file with the given entries, TOML-quoted by hand."""
    lines = [f'"{written}" = "{phonetic}"' for written, phonetic in entries.items()]
    (folder / f"{voice}.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _speak_inputs(text: str, voice: str, declared: list[str]) -> dict[str, object]:
    """Piece inputs for one seeded speak clip with the declared lexicon words."""
    return {
        "voice": voice,
        "model": "voxcpm2",
        "language": "es",
        "lexicon-words": declared,
        "clip": [{"name": "intro", "text": text, "seed": SEED}],
    }


def test_three_entries_rewrite_clip_text_before_the_speak_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three hard words reach the synthesis body spelled as spoken."""
    module = _import_runner(monkeypatch, tmp_path)
    _write_lexicon(tmp_path, "narradora", ENTRIES)
    monkeypatch.setattr(module.lexicon, "LEXICON_DIR", tmp_path)
    clips = module._clips(_speak_inputs(TEXT, "narradora", list(ENTRIES)))
    assert clips[0]["text"] == PHONETIC
    assert module._speak_body(clips[0], SEED)["input"] == PHONETIC


def test_voice_without_a_file_passes_text_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No lexicon file for the voice: the text reaches synthesis intact."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module.lexicon, "LEXICON_DIR", tmp_path)
    clips = module._clips(_speak_inputs(TEXT, "narradora", []))
    assert clips[0]["text"] == TEXT
    assert module._speak_body(clips[0], SEED)["input"] == TEXT


def test_declared_word_without_an_entry_fails_naming_word_and_voice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A declared word the file does not name fails (core: invalid_input)."""
    module = _import_runner(monkeypatch, tmp_path)
    _write_lexicon(tmp_path, "narradora", {"LaTeX": "latej"})
    monkeypatch.setattr(module.lexicon, "LEXICON_DIR", tmp_path)
    with pytest.raises(ValueError) as caught:
        module._clips(_speak_inputs(TEXT, "narradora", ["LaTeX", MISSING_WORD]))
    message = str(caught.value)
    assert MISSING_WORD in message
    assert "narradora" in message


def test_declared_word_with_no_lexicon_file_fails_naming_word_and_voice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A voice with no lexicon file makes every declared entry invalid_input."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module.lexicon, "LEXICON_DIR", tmp_path)
    with pytest.raises(ValueError) as caught:
        module._clips(_speak_inputs(TEXT, "narradora", ["LaTeX"]))
    message = str(caught.value)
    assert "LaTeX" in message
    assert "narradora" in message


def test_lexicon_words_must_be_a_string_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A non-list lexicon-words fails like a non-list accepted-words."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module.lexicon, "LEXICON_DIR", tmp_path)
    with pytest.raises(ValueError) as bad_type:
        module._clips({**_speak_inputs(TEXT, "narradora", []), "lexicon-words": "LaTeX"})
    assert "lexicon-words" in str(bad_type.value)
    with pytest.raises(ValueError) as bad_item:
        module._clips({**_speak_inputs(TEXT, "narradora", []), "lexicon-words": [1]})
    assert "lexicon-words" in str(bad_item.value)


def test_apply_keeps_word_boundaries_and_prefers_the_longest_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """LaTeXiano stays intact and facetMedia wins over its prefix facet."""
    module = _import_runner(monkeypatch, tmp_path)
    entries = {"LaTeX": "latej", "facetMedia": "faset media", "facet": "faset"}
    assert module.lexicon.apply("LaTeXiano usa LaTeX", entries) == "LaTeXiano usa latej"
    assert module.lexicon.apply("facetMedia y facet", entries) == "faset media y faset"
    assert module.lexicon.apply(TEXT, {}) == TEXT


def test_apply_matches_terms_that_do_not_end_on_a_word_character(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C++ and .NET are technical terms, not boundaries a regex can skip."""
    module = _import_runner(monkeypatch, tmp_path)
    entries = {"C++": "si mas mas", ".NET": "punto net"}
    assert module.lexicon.apply("Uso C++ y .NET", entries) == "Uso si mas mas y punto net"
    assert module.lexicon.apply("ASP.NET no es .NET", entries) == "ASP.NET no es punto net"


def test_an_entry_must_name_a_written_word(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty written word would match every boundary and corrupt the text."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module.lexicon, "LEXICON_DIR", tmp_path)
    (tmp_path / "vacia.toml").write_text('"" = "x"\n', encoding="utf-8")
    with pytest.raises(ValueError) as caught:
        module.lexicon.load("vacia")
    assert "written word" in str(caught.value)


def test_broken_toml_and_non_string_values_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unparseable file or a non-string value fails before synthesis."""
    module = _import_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module.lexicon, "LEXICON_DIR", tmp_path)
    (tmp_path / "rota.toml").write_text('"LaTeX" = \n', encoding="utf-8")
    (tmp_path / "rara.toml").write_text('"LaTeX" = 3\n', encoding="utf-8")
    with pytest.raises(ValueError):
        module.lexicon.load("rota")
    with pytest.raises(ValueError):
        module.lexicon.load("rara")


def test_lexicon_words_passes_schema_validation(tmp_path: Path) -> None:
    """The manifest declares lexicon-words, so a piece carrying it validates."""
    capability = facet_capability("voicestudio.speak")
    validated = validate(capability, _speak_inputs(TEXT, "narradora", ["LaTeX"]), tmp_path)
    assert validated["lexicon-words"] == ["LaTeX"]


def _run_inputs(
    tmp_path: Path,
    inputs: dict[str, object],
    heard: list[str],
    clip_frames: int,
    package: Path = PACKAGE,
) -> tuple[subprocess.CompletedProcess[str], Path]:
    """One `run` verb as a subprocess against the stub backend."""
    out = tmp_path / "out"
    out.mkdir()
    piece = tmp_path / "piece"
    piece.mkdir()
    models = {
        "faster-whisper-small-verify": piece / "faster-whisper-small",
        "faster-whisper-medium-verify": piece / "faster-whisper-medium",
    }
    for folder in models.values():
        folder.mkdir()
    request = _request(out, models, inputs, "voicestudio.speak")
    (tmp_path / "run-request.json").write_text(json.dumps(request), encoding="utf-8")
    result_path = tmp_path / "run-result.json"
    stub_dir = _stub_dir(tmp_path)
    calls = tmp_path / "whisper-calls.jsonl"
    calls.touch()
    process, url, files = _backend(tmp_path, ["ready"], clip_frames=clip_frames)
    try:
        done = subprocess.run(
            [
                sys.executable,
                str(package / "runner.py"),
                "run",
                "--input",
                str(tmp_path / "run-request.json"),
                "--result",
                str(result_path),
            ],
            env={
                **os.environ,
                "PYTHONPATH": str(stub_dir),
                "FACET_SERVER_URL": url,
                "STUB_CALLS": str(calls),
                "STUB_HEARD": json.dumps(heard),
                "FACET_HOME": str(tmp_path / "facet-home"),
            },
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        return done, files["bod"]
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_phonetic_spelling_reaches_the_stub_post_body(tmp_path: Path) -> None:
    """The shipped narradora seed rewrites the POST input before synthesis."""
    text = "Usamos LaTeX y facetMedia a diario."
    phonetic = "Usamos latej y faset media a diario."
    frames = round(len(phonetic) / 15.5 * 24_000)
    done, bodies_path = _run_inputs(
        tmp_path,
        _speak_inputs(text, "narradora", ["LaTeX", "facetMedia"]),
        [phonetic, phonetic],
        frames,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    bodies = _read_lines(bodies_path)
    assert len(bodies) == 1
    assert bodies[0]["input"] == phonetic
    asset = _result(tmp_path / "run-result.json")["assets"][0]
    assert asset["properties"]["transcript"] == phonetic


def test_three_hard_words_reach_the_stub_synthesis(tmp_path: Path) -> None:
    """A piece with three hard words synthesises the phonetic text end to end."""
    frames = round(len(PHONETIC) / 15.5 * 24_000)
    package = tmp_path / "package"
    shutil.copytree(PACKAGE, package, ignore=shutil.ignore_patterns("__pycache__"))
    _write_lexicon(package / "lexicon", "narradora", ENTRIES)
    done, bodies_path = _run_inputs(
        tmp_path,
        _speak_inputs(TEXT, "narradora", list(ENTRIES)),
        [PHONETIC, PHONETIC],
        frames,
        package=package,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    bodies = _read_lines(bodies_path)
    assert [body["input"] for body in bodies] == [PHONETIC]
    asset = _result(tmp_path / "run-result.json")["assets"][0]
    assert asset["properties"]["transcript"] == PHONETIC
    assert asset["properties"]["expected_duration_s"] == round(len(PHONETIC) / 15.5, 3)


def test_missing_entry_fails_before_any_synthesis(tmp_path: Path) -> None:
    """A declared word with no entry fails the run as invalid_input, no POST."""
    done, bodies_path = _run_inputs(
        tmp_path, _speak_inputs(TEXT, "narradora", [MISSING_WORD]), [], 24_000
    )
    output = done.stdout + done.stderr
    assert done.returncode != 0
    assert MISSING_WORD in output
    assert "narradora" in output
    assert _read_lines(bodies_path) == []
