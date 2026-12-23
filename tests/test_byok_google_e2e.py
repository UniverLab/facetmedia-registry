"""byok-google through the real installed facet: pull, store a fake key, run, check and preview.

The provider is a fake HTTP server on 127.0.0.1 that answers with the
Interactions shape the runner reads. Only the test's own copy of the package
points at it; the shipped runner keeps the vendor's address. No network, no
real key, and nothing under ~/.facet.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

from byok_e2e_support import (
    Answer,
    assert_key_absent,
    facet,
    facet_env,
    fake_provider,
    install,
    make_registry,
    png_bytes,
    write_piece,
)

PACKAGE = "byok-google"
CAPABILITY = "byok-google.generate"
SECRET = "byok-google-api-key"
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"
INTERACTIONS_PATH = "/v1beta/interactions"
RAW_NAME = "raw-answer.json"
IMAGE = "image-1.png"
EXIT_OK = 0
EXIT_RUNNER_FAILED = 9
#: A home path as long as a real one, so no test depends on a short temporary path.
LONG_HOME = "facet-home-" + "long-path-segment-" * 3


def _answer_with_image(width: int = 1024, height: int = 1024) -> bytes:
    """The documented Interactions answer: one model_output image step and its usage."""
    data = base64.b64encode(png_bytes(width, height)).decode("ascii")
    payload = {
        "steps": [
            {
                "type": "model_output",
                "content": [{"type": "image", "mime_type": "image/png", "data": data}],
            }
        ],
        "usage": {"total_tokens": 1290},
    }
    return json.dumps(payload).encode("utf-8")


def _installed(tmp_path: Path, url: str) -> tuple[dict[str, str], Path]:
    """The scratch home and env with the copied package pointing at the fake provider."""
    home = tmp_path / LONG_HOME
    home.mkdir(exist_ok=True)
    registry = make_registry(tmp_path, PACKAGE, ENDPOINT, url + INTERACTIONS_PATH)
    env = facet_env(home, registry)
    install(env, tmp_path, PACKAGE, SECRET)
    return env, home


def _piece(tmp_path: Path) -> Path:
    folder = tmp_path / "piece"
    folder.mkdir(exist_ok=True)
    return write_piece(folder, CAPABILITY, {"prompt": "A workbench vice in cast aluminium."})


def test_run_verify_check_and_preview_through_facet(tmp_path: Path) -> None:
    answer = Answer(body=_answer_with_image())
    with fake_provider(answer) as url:
        env, _home = _installed(tmp_path, url)
        piece = _piece(tmp_path)
        out = tmp_path / "out"
        ran = facet(["--json", "run", CAPABILITY, str(piece), "--out", str(out)], env, tmp_path)
        assert ran.returncode == EXIT_OK, ran.stderr
        assert len(answer.seen) == 1
        assert answer.seen[0]["path"] == INTERACTIONS_PATH
        assert (out / IMAGE).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        assert json.loads(ran.stdout)["ok"] is True
        checked = facet(["check", str(out / IMAGE)], env, tmp_path)
        assert checked.returncode == EXIT_OK, checked.stderr
        previewed = facet(
            ["preview", str(out / IMAGE), "--no-open", "--idle-timeout", "1"], env, tmp_path
        )
        assert previewed.returncode == EXIT_OK, previewed.stderr
        preview = json.loads((out / (IMAGE + ".preview.json")).read_text(encoding="utf-8"))
        assert preview["kind"] == "image"
        assert (preview["width"], preview["height"]) == (1024, 1024)
        assert_key_absent(ran.stdout, ran.stderr, checked.stdout, previewed.stdout)


def test_an_answer_with_no_image_exits_9_and_saves_the_raw_answer(tmp_path: Path) -> None:
    answer = Answer(body=json.dumps({"steps": [], "usage": {}}).encode("utf-8"))
    with fake_provider(answer) as url:
        env, _home = _installed(tmp_path, url)
        piece = _piece(tmp_path)
        ran = facet(["--json", "run", CAPABILITY, str(piece)], env, tmp_path)
    assert ran.returncode == EXIT_RUNNER_FAILED
    saved = piece.parent / RAW_NAME
    assert saved.is_absolute()
    assert str(saved) in ran.stdout + ran.stderr
    assert saved.exists()
    assert json.loads(saved.read_text(encoding="utf-8")) == {"steps": [], "usage": {}}
    assert_key_absent(ran.stdout, ran.stderr, saved.read_text(encoding="utf-8"))


def test_a_second_unreadable_answer_keeps_the_first_raw_answer(tmp_path: Path) -> None:
    answer = Answer(body=b'{"steps": [], "first": true}')
    with fake_provider(answer) as url:
        env, _home = _installed(tmp_path, url)
        piece = _piece(tmp_path)
        facet(["--json", "run", CAPABILITY, str(piece)], env, tmp_path)
        answer.body = b'{"steps": [], "second": true}'
        facet(["--json", "run", CAPABILITY, str(piece)], env, tmp_path)
    assert json.loads((piece.parent / RAW_NAME).read_text(encoding="utf-8")) == {
        "steps": [],
        "first": True,
    }
    assert json.loads((piece.parent / "raw-answer-2.json").read_text(encoding="utf-8")) == {
        "steps": [],
        "second": True,
    }


def test_an_http_500_exits_9_and_says_it_may_have_been_charged(tmp_path: Path) -> None:
    body = json.dumps({"error": {"message": "internal failure"}}).encode("utf-8")
    answer = Answer(status=500, body=body)
    with fake_provider(answer) as url:
        env, _home = _installed(tmp_path, url)
        piece = _piece(tmp_path)
        ran = facet(["--json", "run", CAPABILITY, str(piece)], env, tmp_path)
    assert ran.returncode == EXIT_RUNNER_FAILED
    assert "may still have been charged" in ran.stdout + ran.stderr
    assert "internal failure" in ran.stdout + ran.stderr
    assert_key_absent(ran.stdout, ran.stderr)
    assert SECRET not in ran.stdout + ran.stderr
