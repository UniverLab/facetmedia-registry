"""The byok-stt adapter: manifest, dry run, run, skill.

The dry run sends nothing and reads no key, so these tests run the
runner in-process against a stub ``facet_runner_sdk`` and a stub
``urlopen``: any test that touches the network fails. The refusals below
are the runner's own checks for what the manifest schema cannot express.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import sys
import tomllib
import types
import urllib.error
import wave
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "byok-stt"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
CAPABILITY = MANIFEST["capabilities"]["transcribe"]
INPUTS = CAPABILITY["inputs"]
KEY = "sk-byok-stt-KEY-12345-never-log"
SECRET_ENV = "FACET_SECRET_BYOK_STT_API_KEY"
#: One second of audio in minutes, the dry run's billing unit.
ONE_SECOND_MINUTES = 0.0167
#: One second of audio at the adapter's declared per-minute price.
ONE_SECOND_AMOUNT = 0.0001
#: Longest one-line description the core wizard shows; mirrors the core limit.
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200


def _stub_sdk(calls: list[str]) -> types.ModuleType:
    stub = types.ModuleType("facet_runner_sdk")

    class Request:
        def __init__(self, data: dict[str, Any]) -> None:
            self.verb = str(data.get("verb", ""))
            self.capability = str(data.get("capability", ""))
            self.depth = str(data.get("depth", "quick"))
            self.inputs = dict(data.get("inputs") or {})
            self.out_dir = Path(str(data.get("out_dir", "")))
            self.piece_dir = Path(str(data.get("piece_dir", "")))
            self.assets = [Path(str(item)) for item in data.get("assets") or []]
            self.sources = [item for item in data.get("sources") or []]
            self.post = dict(data.get("post") or {})

    class Runner:
        def __init__(self) -> None:
            self._verbs: dict[str, Any] = {}

        def verb(self, name: str):  # type: ignore[no-untyped-def]
            def register(function):  # type: ignore[no-untyped-def]
                self._verbs[name] = function
                return function

            return register

        def main(self) -> None:
            raise SystemExit(0)

    def secret(name: str) -> str:
        calls.append(name)
        variable = f"FACET_SECRET_{name.upper().replace('-', '_')}"
        try:
            return os.environ[variable]
        except KeyError:
            raise KeyError(f"secret {name} is not set; run facet secret set") from None

    stub.Request = Request  # type: ignore[attr-defined]
    stub.Runner = Runner  # type: ignore[attr-defined]
    stub.secret = secret  # type: ignore[attr-defined]
    return stub


CALLS: list[str] = []
STUB = _stub_sdk(CALLS)
sys.modules["facet_runner_sdk"] = STUB


def _load_runner() -> Any:
    if "byok_stt_runner" in sys.modules:
        return sys.modules["byok_stt_runner"]
    spec = importlib.util.spec_from_file_location("byok_stt_runner", PACKAGE / "runner.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["byok_stt_runner"] = module
    with contextlib.suppress(SystemExit):
        spec.loader.exec_module(module)
    return module


RUNNER = _load_runner()
TRANSCRIPT = {
    "results": {
        "channels": [{"alternatives": [{"transcript": "hola taller", "words": [{"word": "hola"}]}]}]
    }
}


class _FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: Any) -> bool:
        return False


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(request: Any, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the test must stub the network first")

    monkeypatch.setattr(RUNNER.urllib.request, "urlopen", _boom)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SECRET_ENV, raising=False)
    CALLS.clear()


@pytest.fixture()
def piece(tmp_path: Path) -> Path:
    """A one-second WAV interview beside the piece."""
    wav = tmp_path / "entrevista.wav"
    with wave.open(str(wav), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * 16000)
    return tmp_path


def _request(tmp_path: Path, inputs: dict[str, Any], **extra: Any) -> Any:
    data = {
        "verb": "dry-run",
        "capability": "byok-stt.transcribe",
        "depth": "quick",
        "inputs": inputs,
        "out_dir": str(tmp_path),
        "piece_dir": str(tmp_path),
        "assets": [],
        "sources": [],
        "post": {},
    }
    data.update(extra)
    return STUB.Request(data)  # type: ignore[attr-defined]


def _inputs(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"audio": "entrevista.wav"}
    base.update(overrides)
    return base


# The manifest: a paid transcription adapter beside the local default.


def test_the_package_is_a_light_cpu_python_env() -> None:
    assert MANIFEST["name"] == "byok-stt"
    assert MANIFEST["version"] == "0.1.0"
    assert MANIFEST["requires_facet"] == ">=0.1.0b2,<0.2"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["facet"] == "voice"
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert MANIFEST["requirements"]["gpu"] is False
    assert MANIFEST["requirements"]["platforms"] == ["linux"]
    assert [entry["spdx"] for entry in MANIFEST["licenses"]] == ["MIT"]


def test_the_vendor_is_a_paid_model_and_the_tool_is_named() -> None:
    assert MANIFEST["provider"] == "Deepgram"
    assert MANIFEST["tool_name"] == "BYOK STT"


def test_the_pyproject_is_stdlib_only_and_locked() -> None:
    pyproject = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["dependencies"] == []
    assert (PACKAGE / "uv.lock").is_file()


def test_the_secret_is_required_and_says_where_it_comes_from() -> None:
    secrets = {entry["name"]: entry for entry in MANIFEST["secrets"]}
    assert set(secrets) == {"byok-stt-api-key"}
    entry = secrets["byok-stt-api-key"]
    assert entry["required"] is True
    assert "repo" in entry["description"].lower()
    assert isinstance(entry["obtain"], str) and entry["obtain"]
    assert entry["link"].startswith("https://")


def test_the_capability_is_transcribe_and_not_a_local_default() -> None:
    assert set(MANIFEST["capabilities"]) == {"transcribe"}
    assert CAPABILITY["kind"] == "text"
    assert CAPABILITY["preview"] == {"viewer": "generic"}
    assert "transcribe" in CAPABILITY["summary"].lower()
    assert CAPABILITY["i18n"]["es"]["summary"]


def test_the_inputs_take_audio_and_a_model() -> None:
    assert INPUTS["audio"]["type"] == "path"
    assert INPUTS["audio"]["required"] is True
    assert INPUTS["model"]["values"] == ["nova-3"]


def test_the_registry_indexes_the_package() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "byok-stt" in names


def test_the_local_default_is_untouched() -> None:
    whisper = tomllib.loads(
        (ROOT / "packages" / "whisper" / "package.toml").read_text(encoding="utf-8")
    )
    assert "transcribe" in whisper["capabilities"]


# The dry run: cost without credentials, secret never read.


def test_dry_run_quotes_the_cost_with_no_secrets(piece: Path) -> None:
    out = RUNNER.dry_run(_request(piece, _inputs()))
    assert out["texts"][0]["cost"] == {
        "model": "nova-3",
        "units": ONE_SECOND_MINUTES,
        "unit": "minute",
        "amount": ONE_SECOND_AMOUNT,
        "currency": "USD",
    }
    assert out["texts"][0]["seconds"] == 1.0
    assert out["texts"][0]["account"] == "(not set)"


def test_dry_run_names_the_missing_secret_and_sends_nothing(piece: Path) -> None:
    out = RUNNER.dry_run(_request(piece, _inputs()))
    assert any(
        "byok-stt-api-key is not set" in warning and "facet auth login byok-stt" in warning
        for warning in out["warnings"]
    )


def test_dry_run_never_reads_the_secret(piece: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    out = RUNNER.dry_run(_request(piece, _inputs()))
    assert CALLS == []
    assert KEY not in json.dumps(out)


def test_dry_run_warns_that_non_wav_is_estimated(tmp_path: Path) -> None:
    (tmp_path / "nota.mp3").write_bytes(b"ID3" + b"\x00" * 32000)
    out = RUNNER.dry_run(_request(tmp_path, _inputs(audio="nota.mp3")))
    assert any("estimated" in warning for warning in out["texts"][0]["warnings"])


def test_dry_run_refuses_a_missing_recording(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not a file"):
        RUNNER.dry_run(_request(tmp_path, _inputs(audio="missing.wav")))


def test_dry_run_refuses_an_unknown_model(piece: Path) -> None:
    with pytest.raises(ValueError, match="unknown model"):
        RUNNER.dry_run(_request(piece, _inputs(model="nope")))


# The run: key to its own header, never to any artifact.


def _auth_of(request: Any) -> str | None:
    for name, value in request.header_items():
        if name.lower() == "authorization":
            return str(value)
    return None


def test_run_sends_the_key_in_its_own_header_only(
    piece: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    seen: list[Any] = []

    def _fake(request: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append(request)
        return _FakeResponse(json.dumps(TRANSCRIPT).encode())

    monkeypatch.setattr(RUNNER.urllib.request, "urlopen", _fake)
    out = RUNNER.run(_request(piece, _inputs()))
    assert len(seen) == 1
    assert seen[0].full_url.startswith("https://api.deepgram.com/v1/listen")
    assert _auth_of(seen[0]) == f"Bearer {KEY}"
    assert KEY not in json.dumps(out)
    assert CALLS == ["byok-stt-api-key"]
    assert out["text"]["cost"]["units"] == ONE_SECOND_MINUTES
    sidecar = json.loads((piece / "entrevista.json").read_text(encoding="utf-8"))
    assert sidecar["transcript"] == "hola taller"
    assert KEY not in (piece / "entrevista.json").read_text(encoding="utf-8")


def test_run_fails_closed_without_the_key(piece: Path) -> None:
    with pytest.raises(ValueError, match="facet auth login byok-stt"):
        RUNNER.run(_request(piece, _inputs()))


def test_run_refuses_an_empty_vendor_answer(piece: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)

    def _fake(request: Any, *args: Any, **kwargs: Any) -> Any:
        return _FakeResponse(json.dumps({"results": {}}).encode())

    monkeypatch.setattr(RUNNER.urllib.request, "urlopen", _fake)
    with pytest.raises(ValueError, match="no transcript"):
        RUNNER.run(_request(piece, _inputs()))


def test_run_hides_a_vendor_failure(piece: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)

    def _fake(request: Any, *args: Any, **kwargs: Any) -> Any:
        raise urllib.error.URLError("down")

    monkeypatch.setattr(RUNNER.urllib.request, "urlopen", _fake)
    with pytest.raises(ValueError, match="vendor call failed") as excinfo:
        RUNNER.run(_request(piece, _inputs()))
    assert KEY not in str(excinfo.value)


# Verify and preview: the asset, the sidecar, never the key.


def _receipt() -> dict[str, Any]:
    return {
        "tool": {"name": "BYOK STT", "version": "0.1.0"},
        "text": {
            "provider": "Deepgram",
            "model": "nova-3",
            "state": "transcribed",
            "files": ["entrevista.json"],
            "cost": {
                "model": "nova-3",
                "units": ONE_SECOND_MINUTES,
                "unit": "minute",
                "amount": ONE_SECOND_AMOUNT,
                "currency": "USD",
            },
        },
    }


def _sidecar(tmp_path: Path) -> None:
    (tmp_path / "entrevista.json").write_text(
        json.dumps({"transcript": "hola taller", "words": [{"word": "hola"}]})
    )


def test_verify_checks_the_sidecar_and_its_words(piece: Path) -> None:
    _sidecar(piece)
    out = RUNNER.verify(_request(piece, _inputs(), post=_receipt()))
    assert out == {"state": "transcribed", "words": 1}
    assert CALLS == []
    assert KEY not in json.dumps(out)


def test_verify_refuses_a_sidecar_without_words(piece: Path) -> None:
    (piece / "entrevista.json").write_text(json.dumps({"transcript": "hola"}))
    with pytest.raises(ValueError, match="no timed words"):
        RUNNER.verify(_request(piece, _inputs(), post=_receipt()))


def test_verify_refuses_a_missing_sidecar(piece: Path) -> None:
    with pytest.raises(ValueError, match="not beside the receipt"):
        RUNNER.verify(_request(piece, _inputs(), post=_receipt()))


def test_verify_refuses_another_cost(piece: Path) -> None:
    _sidecar(piece)
    receipt = _receipt()
    receipt["text"]["cost"]["amount"] = 999.0
    with pytest.raises(ValueError, match="another cost"):
        RUNNER.verify(_request(piece, _inputs(), post=receipt))


def test_preview_carries_model_and_cost_but_never_the_key(piece: Path) -> None:
    receipt_path = piece / "receipt.json"
    receipt_path.write_text(json.dumps(_receipt()))
    req = _request(piece, _inputs(), assets=[str(receipt_path)])
    out = RUNNER.preview(req)
    name = out["assets"][0]["file"]
    text = (piece / name).read_text(encoding="utf-8")
    assert KEY not in text
    data = json.loads(text)
    assert data["model"] == "nova-3"
    assert data["cost_estimate"]["amount"] == ONE_SECOND_AMOUNT
    assert CALLS == []


def test_preview_needs_the_receipt(piece: Path) -> None:
    with pytest.raises(ValueError, match="needs the receipt"):
        RUNNER.preview(_request(piece, _inputs()))


# Doctor: secrets at quick, the vendor at full.


def test_doctor_quick_names_the_missing_key_without_reading_it(piece: Path) -> None:
    out = RUNNER.doctor(_request(piece, _inputs()))
    assert CALLS == []
    check = next(item for item in out["checks"] if item["name"] == "byok-stt-api-key")
    assert check["ok"] is False
    assert "facet auth login byok-stt" in check["fix"]
    assert KEY not in json.dumps(out)


def test_doctor_full_asks_the_vendor(piece: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    seen: list[Any] = []

    def _fake(request: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append(request)
        return _FakeResponse(b"{}")

    monkeypatch.setattr(RUNNER.urllib.request, "urlopen", _fake)
    out = RUNNER.doctor(_request(piece, _inputs(), depth="full"))
    session = next(item for item in out["checks"] if item["name"] == "session")
    assert session["ok"] is True
    assert _auth_of(seen[0]) == f"Bearer {KEY}"
    assert KEY not in json.dumps(out)


def test_doctor_full_reports_a_refused_key(piece: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)

    def _fake(request: Any, *args: Any, **kwargs: Any) -> Any:
        raise urllib.error.URLError("no")

    monkeypatch.setattr(RUNNER.urllib.request, "urlopen", _fake)
    out = RUNNER.doctor(_request(piece, _inputs(), depth="full"))
    session = next(item for item in out["checks"] if item["name"] == "session")
    assert session["ok"] is False
    assert KEY not in json.dumps(out)


# The skill: pricing, data policy and the auth handoff.


def _skill() -> str:
    return (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")


def test_the_skill_front_matter_names_the_package() -> None:
    first, second, _rest = _skill().split("---", 2)
    assert first == ""
    assert "name: byok-stt" in second.splitlines()
    description = next(
        line.removeprefix("description:").strip()
        for line in second.splitlines()
        if line.startswith("description:")
    )
    assert DESCRIPTION_MIN <= len(description) <= DESCRIPTION_MAX


def test_the_skill_states_pricing_per_model() -> None:
    body = _skill()
    assert "## Pricing and data" in body
    assert "nova-3" in body
    assert "$0.0043" in body
    assert "minute" in body


def test_the_skill_names_the_key_handoff_and_never_handles_a_secret() -> None:
    body = _skill()
    assert "## Authentication" in body
    assert "byok-stt-api-key" in body
    assert "facet auth login byok-stt" in body
    assert "never handles a secret" in body
