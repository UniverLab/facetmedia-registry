"""The byok-video package runner: paid clips with your own key.

Five verbs on the runner SDK. ``dry-run`` sends nothing: it renders the
request, estimates the cost from the duration alone and names the missing
secret without reading any key. ``run`` reads the stored API key, asks the
vendor to render the clip, downloads it, saves it beside the piece and
answers the receipt's ``video`` object. ``verify`` checks the receipt file
exists and the receipt's model and cost match the inputs. ``preview``
writes the generic preview beside the receipt. ``doctor`` checks the
secret at ``quick`` and asks the vendor who the key belongs to at ``full``.

Video has no local generative default (hyperframes and shorts assemble;
they do not generate), so ``clip`` is new, not a replacement. The key
travels in one place only: this runner's own HTTPS Authorization header.
It never appears in receipts, previews, logs or errors.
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
PROVIDER = "ByteDance Seedance"
#: The paid model this adapter renders, and what one second costs.
MODEL = "seedance-1-0-pro"
COST = {"model": MODEL, "unit": "second", "amount": 0.10, "currency": "USD"}
#: Where the key is read from: the secrets store, never the environment directly.
SECRET_NAME = "byok-video-api-key"
#: What the dry run names as the account: it sends nothing, so it reads none.
UNREAD_ACCOUNT = "(not set)"
#: The clip's length in whole seconds, from two to twelve.
MIN_SECONDS = 2
MAX_SECONDS = 12
#: The vendor's task endpoint; the key rides its Authorization header.
ENDPOINT = "https://api.seedance.ai/v1/clips"
#: The vendor's key check; a GET that bills nothing.
ME_ENDPOINT = "https://api.seedance.ai/v1/user"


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
        raise ValueError(f"unknown model {model!r}: this adapter renders {MODEL}")
    return MODEL


def _prompt(inputs: Mapping[str, Any]) -> str:
    """The shot the piece describes, refused when it is empty."""
    prompt = inputs.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("the piece has no prompt")
    return prompt


def _seconds(inputs: Mapping[str, Any]) -> int:
    """The clip's length in whole seconds, from two to twelve."""
    seconds = inputs.get("duration-seconds", 5)
    if isinstance(seconds, bool) or not isinstance(seconds, int):
        raise ValueError("duration-seconds is not an integer")
    if seconds < MIN_SECONDS or seconds > MAX_SECONDS:
        raise ValueError(
            f"duration-seconds renders {MIN_SECONDS} to {MAX_SECONDS} seconds, not {seconds}"
        )
    return seconds


def _cost(seconds: int) -> dict[str, Any]:
    """The cost estimate for this many seconds, from the inputs alone."""
    return {
        "model": MODEL,
        "units": seconds,
        "unit": str(COST["unit"]),
        "amount": round(seconds * float(COST["amount"]), 4),
        "currency": str(COST["currency"]),
    }


def _headers(key: str) -> dict[str, str]:
    """The request headers: the key rides Authorization and nothing else."""
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def _post_json(url: str, key: str, payload: dict[str, Any]) -> Any:
    """POST a JSON payload with the key, answering the parsed body."""
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=_headers(key))
    try:
        with urllib.request.urlopen(request) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, ValueError) as exc:
        raise ValueError(f"the vendor call failed: {exc}") from None


def _get_bytes(url: str) -> bytes:
    """GET a rendered clip URL, answering the raw bytes.

    The download carries no Authorization header: the clip URL the vendor
    answers is already authenticated (and may point at third-party
    storage), so the key must never ride it. The key travels only to the
    vendor's own API endpoint in ``_post_json``.
    """
    request = urllib.request.Request(url)
    try:
        with urllib.request.urlopen(request) as response:
            return response.read()
    except urllib.error.URLError as exc:
        raise ValueError(f"the vendor download failed: {exc}") from None


def _secret_env() -> str:
    """The environment variable the secrets store maps this key to."""
    return "FACET_SECRET_" + SECRET_NAME.upper().replace("-", "_")


def _missing() -> list[str]:
    """The missing key as its fix, naming it without ever reading its value."""
    if _secret_env() in os.environ:
        return []
    return [f"secret {SECRET_NAME} is not set; run facet auth login byok-video"]


@runner.verb("dry-run")
def dry_run(req: Request) -> dict[str, Any]:
    inputs = dict(req.inputs)
    prompt = _prompt(inputs)
    _model(inputs)
    seconds = _seconds(inputs)
    rendered = {
        "prompt": prompt,
        "model": MODEL,
        "seconds": seconds,
        "account": UNREAD_ACCOUNT,
        "warnings": [],
        "cost": _cost(seconds),
    }
    group = [
        *_missing(),
        "paid generation on your own key; never a local default",
        "the dry run makes no network call and reads no key",
    ]
    return {"videos": [rendered], "warnings": group}


def _clip_url(payload: Any) -> str:
    """The download URL the vendor answers for a rendered clip."""
    if not isinstance(payload, dict) or not isinstance(payload.get("clip_url"), str):
        raise ValueError("the vendor answered no clip")
    return str(payload["clip_url"])


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    inputs = dict(req.inputs)
    prompt = _prompt(inputs)
    _model(inputs)
    seconds = _seconds(inputs)
    try:
        key = secret(SECRET_NAME)
    except KeyError:
        raise ValueError(
            f"secret {SECRET_NAME} is not set; run facet auth login byok-video"
        ) from None
    payload = _post_json(
        ENDPOINT, key, {"model": MODEL, "prompt": prompt, "duration_seconds": seconds}
    )
    clip = _get_bytes(_clip_url(payload))
    if not clip:
        raise ValueError("the vendor answered no clip")
    name = "clip.mp4"
    (req.out_dir / name).write_bytes(clip)
    return {
        "tool": _tool(),
        "video": {
            "provider": PROVIDER,
            "model": MODEL,
            "state": "generated",
            "files": [name],
            "cost": _cost(seconds),
        },
    }


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    receipt = req.post.get("video")
    if not isinstance(receipt, dict):
        raise ValueError("the receipt names no video")
    inputs = dict(req.inputs)
    if receipt.get("model") != _model(inputs):
        raise ValueError("the receipt holds another model")
    if receipt.get("cost") != _cost(_seconds(inputs)):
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
    video = receipt.get("video")
    if not isinstance(video, dict):
        raise ValueError("the receipt holds another video")
    files = video.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError("the receipt names no files")
    names = [str(name) for name in files]
    summary = f"1 clip on {PROVIDER} {MODEL}, generated"[:160]
    data = {
        "preview": 1,
        "kind": "video",
        "summary": summary,
        "provider": PROVIDER,
        "model": MODEL,
        "cost_estimate": video.get("cost"),
        "videos": names,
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
            f"secret {SECRET_NAME} is not set; run facet auth login byok-video",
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
            "run facet auth login byok-video",
        )
    return _check("session", True, f"the vendor answers for {PROVIDER}")


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [_check("imports", True, "urllib answers"), _doctor_secret()]
    if req.depth == "full":
        checks.append(_doctor_session())
    return {"checks": checks}


runner.main()
