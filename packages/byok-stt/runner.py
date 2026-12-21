"""The byok-stt package runner: paid transcription with your own key.

Five verbs on the runner SDK. ``dry-run`` sends nothing: it measures the
audio, estimates the cost from the duration alone and names the missing
secret without reading any key. ``run`` reads the stored API key, sends
the audio to the vendor's transcription endpoint, saves the timed sidecar
beside the piece and answers the receipt's ``text`` object. ``verify``
checks the sidecar exists and holds timed words. ``preview`` writes the
generic preview beside the receipt. ``doctor`` checks the secret at
``quick`` and asks the vendor who the key belongs to at ``full``.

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
import wave
from collections.abc import Mapping
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from facet_runner_sdk import Request, Runner, secret

runner = Runner()

#: The vendor this adapter bills, as receipts and previews name it.
PROVIDER = "Deepgram"
#: The paid model this adapter transcribes, and what one minute costs.
MODEL = "nova-3"
COST = {"model": MODEL, "unit": "minute", "amount": 0.0043, "currency": "USD"}
#: Where the key is read from: the secrets store, never the environment directly.
SECRET_NAME = "byok-stt-api-key"
#: What the dry run names as the account: it sends nothing, so it reads none.
UNREAD_ACCOUNT = "(not set)"
#: Bytes per second assumed for a non-WAV recording, documented as an estimate.
GUESS_BYTES_PER_SECOND = 16000
#: The vendor's transcription endpoint; the key rides its Authorization header.
ENDPOINT = "https://api.deepgram.com/v1/listen?model=nova-3&smart_format=true"
#: The vendor's key check; a GET that bills nothing.
ME_ENDPOINT = "https://api.deepgram.com/v1/projects"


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
        raise ValueError(f"unknown model {model!r}: this adapter transcribes {MODEL}")
    return MODEL


def _audio(req: Request, inputs: Mapping[str, Any]) -> Path:
    """The recording the piece names, resolved against the piece directory."""
    name = inputs.get("audio")
    if not isinstance(name, str) or not name:
        raise ValueError("the piece names no audio")
    path = req.piece_dir / name
    if not path.is_file():
        raise ValueError(f"{name} is not a file in the piece")
    return path


def _duration_seconds(path: Path) -> tuple[float, bool]:
    """The recording's length and whether it was measured, not guessed."""
    if path.suffix.lower() == ".wav":
        try:
            with wave.open(str(path), "rb") as handle:
                frames = handle.getnframes()
                rate = handle.getframerate()
                if rate > 0 and frames >= 0:
                    return frames / rate, True
        except (wave.Error, OSError):
            raise ValueError(f"{path.name} is not a readable recording") from None
    try:
        size = path.stat().st_size
    except OSError:
        raise ValueError(f"{path.name} cannot be read") from None
    return size / GUESS_BYTES_PER_SECOND, False


def _cost(seconds: float) -> dict[str, Any]:
    """The cost estimate for this many seconds, from the inputs alone."""
    minutes = round(seconds / 60, 4)
    return {
        "model": MODEL,
        "units": minutes,
        "unit": str(COST["unit"]),
        "amount": round(minutes * float(COST["amount"]), 4),
        "currency": str(COST["currency"]),
    }


def _headers(key: str, mime: str) -> dict[str, str]:
    """The request headers: the key rides Authorization and nothing else."""
    return {"Authorization": f"Bearer {key}", "Content-Type": mime}


def _mime(path: Path) -> str:
    """The audio MIME the suffix names, WAV by default."""
    return {
        ".wav": "audio/wav",
        ".mp3": "audio/mpeg",
        ".m4a": "audio/mp4",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
    }.get(path.suffix.lower(), "audio/wav")


def _post_audio(url: str, key: str, path: Path) -> Any:
    """POST the recording with the key, answering the parsed transcript."""
    try:
        data = path.read_bytes()
    except OSError:
        raise ValueError(f"{path.name} cannot be read") from None
    request = urllib.request.Request(url, data=data, headers=_headers(key, _mime(path)))
    try:
        with urllib.request.urlopen(request) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, ValueError) as exc:
        raise ValueError(f"the vendor call failed: {exc}") from None


def _secret_env() -> str:
    """The environment variable the secrets store maps this key to."""
    return "FACET_SECRET_" + SECRET_NAME.upper().replace("-", "_")


def _missing() -> list[str]:
    """The missing key as its fix, naming it without ever reading its value."""
    if _secret_env() in os.environ:
        return []
    return [f"secret {SECRET_NAME} is not set; run facet auth login byok-stt"]


@runner.verb("dry-run")
def dry_run(req: Request) -> dict[str, Any]:
    inputs = dict(req.inputs)
    _model(inputs)
    path = _audio(req, inputs)
    seconds, measured = _duration_seconds(path)
    warnings = []
    if not measured:
        warnings.append(f"{path.name} is not WAV: the duration is estimated from its size")
    rendered = {
        "audio": path.name,
        "model": MODEL,
        "seconds": round(seconds, 2),
        "account": UNREAD_ACCOUNT,
        "warnings": warnings,
        "cost": _cost(seconds),
    }
    group = [
        *_missing(),
        "paid transcription on your own key; local models stay the default",
        "the dry run makes no network call and reads no key",
    ]
    return {"texts": [rendered], "warnings": group}


def _transcript(payload: Any) -> dict[str, Any]:
    """The transcript and its timed words, refused when either is missing."""
    try:
        channel = payload["results"]["channels"][0]["alternatives"][0]
    except (KeyError, IndexError, TypeError):
        raise ValueError("the vendor answered no transcript") from None
    if not isinstance(channel, dict):
        raise ValueError("the vendor answered no transcript") from None
    text = channel.get("transcript")
    words = channel.get("words")
    if not isinstance(text, str) or not text:
        raise ValueError("the vendor answered no transcript") from None
    if not isinstance(words, list) or not words:
        raise ValueError("the vendor answered no timed words") from None
    return {"transcript": text, "words": words}


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    inputs = dict(req.inputs)
    _model(inputs)
    path = _audio(req, inputs)
    seconds, _measured = _duration_seconds(path)
    try:
        key = secret(SECRET_NAME)
    except KeyError:
        raise ValueError(
            f"secret {SECRET_NAME} is not set; run facet auth login byok-stt"
        ) from None
    sidecar = _transcript(_post_audio(ENDPOINT, key, path))
    name = f"{path.stem}.json"
    (req.out_dir / name).write_text(json.dumps(sidecar, ensure_ascii=False) + "\n")
    return {
        "tool": _tool(),
        "text": {
            "provider": PROVIDER,
            "model": MODEL,
            "state": "transcribed",
            "files": [name],
            "cost": _cost(seconds),
        },
    }


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    receipt = req.post.get("text")
    if not isinstance(receipt, dict):
        raise ValueError("the receipt names no text")
    inputs = dict(req.inputs)
    if receipt.get("model") != _model(inputs):
        raise ValueError("the receipt holds another model")
    names = receipt.get("files")
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        raise ValueError("the receipt names no files")
    words = 0
    for name in names:
        sidecar_path = req.out_dir / str(name)
        if not sidecar_path.is_file():
            raise ValueError(f"{name} is not beside the receipt")
        try:
            sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
        except ValueError:
            raise ValueError(f"{name} holds no transcript") from None
        entry = sidecar.get("words")
        if not isinstance(entry, list) or not entry:
            raise ValueError(f"{name} holds no timed words")
        words += len(entry)
    seconds, _measured = _duration_seconds(_audio(req, inputs))
    if receipt.get("cost") != _cost(seconds):
        raise ValueError("the receipt holds another cost")
    return {"state": "transcribed", "words": words}


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    if not req.assets:
        raise ValueError("preview needs the receipt")
    receipt = json.loads(req.assets[0].read_text(encoding="utf-8"))
    text = receipt.get("text")
    if not isinstance(text, dict):
        raise ValueError("the receipt holds another text")
    files = text.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError("the receipt names no files")
    names = [str(name) for name in files]
    summary = f"1 transcript on {PROVIDER} {MODEL}, transcribed"[:160]
    data = {
        "preview": 1,
        "kind": "text",
        "summary": summary,
        "provider": PROVIDER,
        "model": MODEL,
        "cost_estimate": text.get("cost"),
        "texts": names,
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
            f"secret {SECRET_NAME} is not set; run facet auth login byok-stt",
        )
    return _check(SECRET_NAME, True, f"{SECRET_NAME} is stored")


def _doctor_session() -> dict[str, Any]:
    """The vendor answers with the stored key, or the failure names the fix."""
    try:
        key = secret(SECRET_NAME)
    except KeyError as exc:
        return _check("session", False, str(exc), str(exc))
    try:
        request = urllib.request.Request(ME_ENDPOINT, headers=_headers(key, "audio/wav"))
        with urllib.request.urlopen(request) as response:
            response.read()
    except urllib.error.URLError:
        return _check(
            "session",
            False,
            "the vendor refused the key",
            "run facet auth login byok-stt",
        )
    return _check("session", True, f"the vendor answers for {PROVIDER}")


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [_check("imports", True, "urllib answers"), _doctor_secret()]
    if req.depth == "full":
        checks.append(_doctor_session())
    return {"checks": checks}


runner.main()
