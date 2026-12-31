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

import pytest
from byok_e2e_support import (
    FAKE_KEY,
    Answer,
    assert_key_absent,
    assert_no_key_window,
    facet,
    facet_env,
    fake_provider,
    files_outside,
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
EXIT_NEEDS_CONFIRMATION = 11
#: The model and size the quote tests select: not the default, so the record must name it.
SELECTED = {"model": "gemini-3.1-flash-image", "size": "2K"}
SELECTED_AMOUNT = 0.101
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


def _pulled(
    tmp_path: Path, url: str, shared_registry: Path, private_facet_bin: Path
) -> tuple[dict[str, str], Path]:
    """The scratch home and env with the package pulled, pointing at the fake provider."""
    home = tmp_path / LONG_HOME
    home.mkdir(exist_ok=True)
    registry = make_registry(
        tmp_path, PACKAGE, ENDPOINT, url + INTERACTIONS_PATH, shared=shared_registry
    )
    env = facet_env(home, registry, private_facet_bin)
    pulled = facet(["pull", "--package", PACKAGE, "--yes"], env, tmp_path)
    assert pulled.returncode == EXIT_OK, pulled.stderr
    return env, home


def _installed(
    tmp_path: Path, url: str, shared_registry: Path, private_facet_bin: Path
) -> tuple[dict[str, str], Path]:
    """The pulled package with the fake key stored in the scratch home."""
    env, home = _pulled(tmp_path, url, shared_registry, private_facet_bin)
    stored = facet(["secret", "set", PACKAGE, SECRET], env, tmp_path, stdin=FAKE_KEY + "\n")
    assert stored.returncode == EXIT_OK, stored.stderr
    return env, home


def _piece(tmp_path: Path, extra: dict[str, str] | None = None) -> Path:
    folder = tmp_path / "piece"
    folder.mkdir(exist_ok=True)
    inputs = {"prompt": "A workbench vice in cast aluminium.", **(extra or {})}
    return write_piece(folder, CAPABILITY, inputs)


def test_run_verify_check_and_preview_through_facet(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    answer = Answer(body=_answer_with_image())
    with fake_provider(answer) as url:
        env, _home = _installed(tmp_path, url, shared_registry, private_facet_bin)
        piece = _piece(tmp_path)
        out = tmp_path / "out"
        ran = facet(
            ["--json", "run", CAPABILITY, str(piece), "--out", str(out), "--yes"],
            env,
            tmp_path,
            stdin="",
        )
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


def test_an_answer_with_no_image_exits_9_and_saves_the_raw_answer(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    answer = Answer(body=json.dumps({"steps": [], "usage": {}}).encode("utf-8"))
    with fake_provider(answer) as url:
        env, _home = _installed(tmp_path, url, shared_registry, private_facet_bin)
        piece = _piece(tmp_path)
        ran = facet(["--json", "run", CAPABILITY, str(piece), "--yes"], env, tmp_path, stdin="")
    assert ran.returncode == EXIT_RUNNER_FAILED
    saved = piece.parent / RAW_NAME
    assert saved.is_absolute()
    assert str(saved) in ran.stdout + ran.stderr
    assert saved.exists()
    assert json.loads(saved.read_text(encoding="utf-8")) == {"steps": [], "usage": {}}
    assert_key_absent(ran.stdout, ran.stderr, saved.read_text(encoding="utf-8"))


def test_a_second_unreadable_answer_keeps_the_first_raw_answer(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    answer = Answer(body=b'{"steps": [], "first": true}')
    with fake_provider(answer) as url:
        env, _home = _installed(tmp_path, url, shared_registry, private_facet_bin)
        piece = _piece(tmp_path)
        yes = ["--json", "run", CAPABILITY, str(piece), "--yes"]
        facet(yes, env, tmp_path, stdin="")
        answer.body = b'{"steps": [], "second": true}'
        facet(yes, env, tmp_path, stdin="")
    assert json.loads((piece.parent / RAW_NAME).read_text(encoding="utf-8")) == {
        "steps": [],
        "first": True,
    }
    assert json.loads((piece.parent / "raw-answer-2.json").read_text(encoding="utf-8")) == {
        "steps": [],
        "second": True,
    }


def test_an_http_500_exits_9_and_says_it_may_have_been_charged(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    body = json.dumps({"error": {"message": "internal failure"}}).encode("utf-8")
    answer = Answer(status=500, body=body)
    with fake_provider(answer) as url:
        env, _home = _installed(tmp_path, url, shared_registry, private_facet_bin)
        piece = _piece(tmp_path)
        ran = facet(["--json", "run", CAPABILITY, str(piece), "--yes"], env, tmp_path, stdin="")
    assert ran.returncode == EXIT_RUNNER_FAILED
    assert "may still have been charged" in ran.stdout + ran.stderr
    assert "internal failure" in ran.stdout + ran.stderr
    assert_key_absent(ran.stdout, ran.stderr)
    assert SECRET not in ran.stdout + ran.stderr


def test_a_dry_run_quotes_with_no_key_stored_and_writes_no_file(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    answer = Answer(body=_answer_with_image())
    with fake_provider(answer) as url:
        env, _home = _pulled(tmp_path, url, shared_registry, private_facet_bin)
        piece = _piece(tmp_path, SELECTED)
        before = sorted(piece.parent.iterdir())
        quoted = facet(["--json", "run", CAPABILITY, str(piece), "--dry-run"], env, tmp_path)
    assert quoted.returncode == EXIT_OK, quoted.stderr
    assert answer.seen == []
    assert sorted(piece.parent.iterdir()) == before
    assert json.loads(quoted.stdout)["ok"] is True
    assert json.loads(quoted.stdout)["data"]["quote"]["amount"] == SELECTED_AMOUNT
    assert_key_absent(quoted.stdout, quoted.stderr)


def test_a_real_run_without_yes_off_a_terminal_exits_11_before_the_provider(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    answer = Answer(body=_answer_with_image())
    with fake_provider(answer) as url:
        env, _home = _installed(tmp_path, url, shared_registry, private_facet_bin)
        piece = _piece(tmp_path, SELECTED)
        ran = facet(["--json", "run", CAPABILITY, str(piece)], env, tmp_path, stdin="")
    assert ran.returncode == EXIT_NEEDS_CONFIRMATION, ran.stderr
    assert answer.seen == []
    assert not (piece.parent / IMAGE).exists()
    assert_key_absent(ran.stdout, ran.stderr)


def test_a_run_with_yes_prints_the_quote_and_records_the_selected_model(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    answer = Answer(body=_answer_with_image())
    with fake_provider(answer) as url:
        env, _home = _installed(tmp_path, url, shared_registry, private_facet_bin)
        piece = _piece(tmp_path, SELECTED)
        out = tmp_path / "out"
        ran = facet(
            ["run", CAPABILITY, str(piece), "--out", str(out), "--yes"],
            env,
            tmp_path,
            stdin="",
        )
        assert ran.returncode == EXIT_OK, ran.stderr
        assert len(answer.seen) == 1
        assert f"quote: {SELECTED_AMOUNT} USD (" in ran.stdout + ran.stderr
        checked = facet(["check", str(out / IMAGE)], env, tmp_path)
    assert checked.returncode == EXIT_OK, checked.stderr
    record = json.loads((out / (IMAGE + ".facet.json")).read_text(encoding="utf-8"))
    assert record["provenance"]["models"] == [{"id": SELECTED["model"], "provider": "Google"}]
    assert record["provenance"]["params"]["cost"]["amount"] == SELECTED_AMOUNT
    assert_key_absent(ran.stdout, ran.stderr, json.dumps(record))


def test_a_second_run_into_the_same_folder_is_refused_before_the_provider(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    answer = Answer(body=_answer_with_image())
    with fake_provider(answer) as url:
        env, _home = _installed(tmp_path, url, shared_registry, private_facet_bin)
        piece = _piece(tmp_path, SELECTED)
        out = tmp_path / "out"
        args = ["--json", "run", CAPABILITY, str(piece), "--out", str(out), "--yes"]
        first = facet(args, env, tmp_path, stdin="")
        assert first.returncode == EXIT_OK, first.stderr
        second = facet(args, env, tmp_path, stdin="")
    assert second.returncode != EXIT_OK
    assert len(answer.seen) == 1
    assert_key_absent(second.stdout, second.stderr)


FREE_TIER_G = (
    "The vendor reports that this model is not available on the free tier. "
    "Billing options are at https://aistudio.google.com/rate-limit; or use another model."
)
DAILY_G = (
    "The vendor reports that the daily quota for this model is used up. "
    "It resets once a day. Billing options are at https://aistudio.google.com/rate-limit."
)
NO_CREDIT_G = (
    "The vendor reports that your Google account has no credit left. "
    "Add credit at https://aistudio.google.com/rate-limit and run again."
)
REFUSED_G = "Google refused the key. Renew it with `facet auth` and run again."
WAIT_G = "Google says there are too many requests. Wait {n} seconds and run again."
OTHER_G = "Google answered HTTP 400. No image was returned."


def _j(error: dict[str, str]) -> bytes:
    return json.dumps({"error": error}).encode("utf-8")


_REFUSED = [
    (
        429,
        _j({"message": "Quota exceeded: limit: 0, model gemini"}),
        {},
        FREE_TIER_G + " (vendor said: Quota exceeded: limit: 0, model gemini)",
    ),
    (
        429,
        _j({"message": "Billing: PerDay quota hit"}),
        {},
        DAILY_G + " (vendor said: Billing: PerDay quota hit)",
    ),
    (402, _j({"message": "Payment needed"}), {}, NO_CREDIT_G + " (vendor said: Payment needed)"),
    (
        429,
        _j({"message": "Credits are depleted"}),
        {},
        NO_CREDIT_G + " (vendor said: Credits are depleted)",
    ),
    (
        429,
        _j({"message": f"slow, echo {FAKE_KEY}"}),
        {"Retry-After": "7", "X-Echo": FAKE_KEY},
        WAIT_G.format(n=7) + " (vendor said: slow, echo [key removed])",
    ),
    (429, b"<html>busy</html>", {}, WAIT_G.format(n=60)),
    (429, _j({}), {"Retry-After": "0"}, WAIT_G.format(n=60)),
    (429, _j({}), {"Retry-After": "5000"}, WAIT_G.format(n=60)),
    (429, _j({}), {"Retry-After": " 007 "}, WAIT_G.format(n=7)),
    (429, _j({}), {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}, WAIT_G.format(n=60)),
    (
        401,
        _j({"message": "API key not valid"}),
        {},
        REFUSED_G + " (vendor said: API key not valid)",
    ),
    (403, _j({}), {}, REFUSED_G),
    (400, _j({"message": "Prompt is empty"}), {}, OTHER_G + " (vendor said: Prompt is empty)"),
]


@pytest.mark.parametrize(("status", "body", "headers", "sentence"), _REFUSED)
def test_a_4xx_refusal_exits_9_with_one_refused_line_and_no_receipt(
    tmp_path: Path,
    status: int,
    body: bytes,
    headers: dict[str, str],
    sentence: str,
    shared_registry: Path,
    private_facet_bin: Path,
) -> None:
    with fake_provider(Answer(status=status, body=body, headers=headers)) as url:
        env, home = _installed(tmp_path, url, shared_registry, private_facet_bin)
        piece = _piece(tmp_path)
        ran = facet(["run", CAPABILITY, str(piece), "--yes"], env, tmp_path, stdin="")
    assert ran.returncode == EXIT_RUNNER_FAILED
    assert f"refused: {sentence}" in ran.stderr
    assert "Traceback" not in ran.stdout + ran.stderr
    left = files_outside(tmp_path, home, tmp_path / "registry")
    assert not [path for path in left if path.suffix in {".png", ".json"}]
    assert_key_absent(ran.stdout, ran.stderr)
    for path in left:
        assert_no_key_window(path.read_text(encoding="utf-8", errors="replace"))
