"""The byok-tts package runner: paid narration with your own key.

Five verbs on the runner SDK. ``dry-run`` sends nothing: it renders the
request, estimates the cost from the text length alone and names the
missing secret without reading any key. ``run`` reads the stored API key,
calls the vendor's speech endpoint, saves the narration beside the piece
and answers the receipt's ``audio`` object. ``verify`` checks the receipt
file exists and the receipt's model and cost match the inputs. ``preview``
writes the generic preview beside the receipt. ``doctor`` checks the
secret at ``quick`` and asks the vendor who the key belongs to at ``full``.

The key travels in one place only: this runner's own HTTPS Authorization
header. It never appears in receipts, previews, logs or errors.
"""

from __future__ import annotations

import json
import os
import sys
import tomllib
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from facet_runner_sdk import Request, Runner, secret

runner = Runner()

#: The vendor this adapter bills, as receipts and previews name it.
PROVIDER = "ElevenLabs"
#: The paid model this adapter speaks, and what a thousand characters cost.
MODEL = "eleven_multilingual_v2"
COST = {"model": MODEL, "unit": "characters", "amount": 0.30, "currency": "USD"}
#: Characters one billing unit holds.
UNIT_CHARS = 1000
#: Where the key is read from: the secrets store, never the environment directly.
SECRET_NAME = "byok-tts-api-key"
#: What the dry run names as the account: it sends nothing, so it reads none.
UNREAD_ACCOUNT = "(not set)"
#: The vendor's speech endpoint; the voice id rides the path, the key its header.
ENDPOINT = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
#: The vendor's key check; a GET that bills nothing.
ME_ENDPOINT = "https://api.elevenlabs.io/v1/user"


def _manifest() -> dict[str, Any]:
    """The parsed package.toml, for the tool identity."""
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _tool() -> dict[str, str]:
    manifest = _manifest()
    return {"name": str(manifest["tool_name"]), "version": str(manifest["version"])}


def _model(inputs: Mapping[str, Any]) -> str:
    """The paid model the piece names, refused when it is not the adapter's."""
    model = inputs.get("model", MODEL)
    if model != MODEL:
        raise ValueError(f"unknown model {model!r}: this adapter speaks {MODEL}")
    return MODEL


def _text(inputs: Mapping[str, Any]) -> str:
    """The narration text, refused when it is empty."""
    text = inputs.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("the piece has no text")
    return text


def _voice(inputs: Mapping[str, Any]) -> str:
    """The voice id the piece names, refused when it is empty."""
    voice = inputs.get("voice-id")
    if not isinstance(voice, str) or not voice.strip():
        raise ValueError("the piece names no voice-id")
    return voice


def _cost(chars: int) -> dict[str, Any]:
    """The cost estimate for this many characters, from the inputs alone."""
    units = (chars + UNIT_CHARS - 1) // UNIT_CHARS
    return {
        "model": MODEL,
        "units": units,
        "unit": f"{UNIT_CHARS} {COST['unit']}",
        "amount": round(units * float(COST["amount"]), 4),
        "currency": str(COST["currency"]),
    }


def _headers(key: str) -> dict[str, str]:
    """The request headers: the key rides Authorization and nothing else."""
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def _post_bytes(url: str, key: str, payload: dict[str, Any]) -> bytes:
    """POST a JSON payload with the key, answering the raw audio bytes."""
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=_headers(key))
    try:
        with urllib.request.urlopen(request) as response:
            return response.read()
    except urllib.error.URLError as exc:
        raise ValueError(f"the vendor call failed: {exc}") from None


def _secret_env() -> str:
    """The environment variable the secrets store maps this key to."""
    return "FACET_SECRET_" + SECRET_NAME.upper().replace("-", "_")


def _missing() -> list[str]:
    """The missing key as its fix, naming it without ever reading its value."""
    if _secret_env() in os.environ:
        return []
    return [f"secret {SECRET_NAME} is not set; run facet auth login byok-tts"]


@runner.verb("dry-run")
def dry_run(req: Request) -> dict[str, Any]:
    inputs = dict(req.inputs)
    text = _text(inputs)
    voice = _voice(inputs)
    _model(inputs)
    rendered = {
        "chars": len(text),
        "voice": voice,
        "model": MODEL,
        "account": UNREAD_ACCOUNT,
        "warnings": [],
        "cost": _cost(len(text)),
    }
    group = [
        *_missing(),
        "paid narration on your own key; local voices stay the default",
        "the dry run makes no network call and reads no key",
    ]
    return {"audios": [rendered], "warnings": group}


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    inputs = dict(req.inputs)
    text = _text(inputs)
    voice = _voice(inputs)
    _model(inputs)
    try:
        key = secret(SECRET_NAME)
    except KeyError:
        raise ValueError(
            f"secret {SECRET_NAME} is not set; run facet auth login byok-tts"
        ) from None
    audio = _post_bytes(ENDPOINT.format(voice_id=voice), key, {"model_id": MODEL, "text": text})
    if not audio:
        raise ValueError("the vendor answered no audio")
    name = "speak.mp3"
    (req.out_dir / name).write_bytes(audio)
    return {
        "tool": _tool(),
        "audio": {
            "provider": PROVIDER,
            "model": MODEL,
            "state": "generated",
            "files": [name],
            "cost": _cost(len(text)),
        },
    }


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    receipt = req.post.get("audio")
    if not isinstance(receipt, dict):
        raise ValueError("the receipt names no audio")
    inputs = dict(req.inputs)
    if receipt.get("model") != _model(inputs):
        raise ValueError("the receipt holds another model")
    if receipt.get("cost") != _cost(len(_text(inputs))):
        raise ValueError("the receipt holds another cost")
    names = receipt.get("files")
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        raise ValueError("the receipt names no files")
    for name in names:
        if not (req.out_dir / str(name)).is_file():
            raise ValueError(f"{name} is not beside the receipt")
    return {"state": "generated", "media": [{"file": str(n)} for n in names]}


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    if not req.assets:
        raise ValueError("preview needs the receipt")
    receipt = json.loads(req.assets[0].read_text(encoding="utf-8"))
    audio = receipt.get("audio")
    if not isinstance(audio, dict):
        raise ValueError("the receipt holds another audio")
    files = audio.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError("the receipt names no files")
    names = [str(name) for name in files]
    summary = f"1 narration on {PROVIDER} {MODEL}, generated"[:160]
    data = {
        "preview": 1,
        "kind": "audio",
        "summary": summary,
        "provider": PROVIDER,
        "model": MODEL,
        "cost_estimate": audio.get("cost"),
        "audios": names,
    }
    name = f"{req.assets[0].name}.preview.json"
    (req.out_dir / name).write_text(json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n")
    return {"assets": [{"file": name}]}


def _check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """One doctor check; every failure names what fixes it."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _doctor_secret() -> dict[str, Any]:
    """Whether the key is stored, checked without ever reading its value."""
    if _secret_env() not in os.environ:
        return _check(
            SECRET_NAME,
            False,
            f"{SECRET_NAME} is not stored",
            f"secret {SECRET_NAME} is not set; run facet auth login byok-tts",
        )
    return _check(SECRET_NAME, True, f"{SECRET_NAME} is stored")


def _doctor_session() -> dict[str, Any]:
    """The vendor answers with the stored key, or the failure names the fix."""
    try:
        key = secret(SECRET_NAME)
    except KeyError as exc:
        return _check("session", False, str(exc), str(exc))
    try:
        request = urllib.request.Request(ME_ENDPOINT, headers=_headers(key))
        with urllib.request.urlopen(request) as response:
            response.read()
    except urllib.error.URLError:
        return _check(
            "session",
            False,
            "the vendor refused the key",
            "run facet auth login byok-tts",
        )
    return _check("session", True, f"the vendor answers for {PROVIDER}")


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [_check("imports", True, "urllib answers"), _doctor_secret()]
    if req.depth == "full":
        checks.append(_doctor_session())
    return {"checks": checks}


runner.main()
