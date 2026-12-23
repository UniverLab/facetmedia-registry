"""The byok-image package runner: paid stills with your own key.

Five verbs on the runner SDK. ``dry-run`` sends nothing: it renders the
request, estimates the cost from the inputs alone and names the missing
secret without reading any key. ``run`` reads the stored API key, calls
the vendor's image endpoint, saves each still beside the piece and answers
the receipt's ``image`` object. ``verify`` checks every receipt file exists
and the receipt's model and cost match the inputs. ``preview`` writes the
generic preview beside the receipt. ``doctor`` checks the secret at
``quick`` and asks the vendor who the key belongs to at ``full``.

The key travels in one place only: this runner's own HTTPS Authorization
header. It never appears in receipts, previews, logs or errors.
"""

from __future__ import annotations

import base64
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
PROVIDER = "OpenAI"
#: The paid model this adapter Speaks, and what one still costs.
MODEL = "gpt-image-1"
COST = {"model": MODEL, "unit": "image", "amount": 0.02, "currency": "USD"}
#: Where the key is read from: the secrets store, never the environment directly.
SECRET_NAME = "byok-image-api-key"
#: What the dry run names as the account: it sends nothing, so it reads none.
UNREAD_ACCOUNT = "(not set)"
#: The most stills one call renders.
MAX_IMAGES = 4
#: The vendor's generation endpoint; the key rides its Authorization header.
ENDPOINT = "https://api.openai.com/v1/images/generations"
#: The vendor's key check; a GET that bills nothing.
MODELS_ENDPOINT = "https://api.openai.com/v1/models"
#: Sizes the vendor renders.
SIZES = ("1024x1024", "1536x1024", "1024x1536")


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


def _count(inputs: Mapping[str, Any]) -> int:
    """How many stills the piece asks for, at most four."""
    count = inputs.get("n", 1)
    if isinstance(count, bool) or not isinstance(count, int):
        raise ValueError("n is not an integer")
    if count < 1 or count > MAX_IMAGES:
        raise ValueError(f"n renders 1 to {MAX_IMAGES} stills, not {count}")
    return count


def _prompt(inputs: Mapping[str, Any]) -> str:
    """The scene the piece describes, refused when it is empty."""
    prompt = inputs.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("the piece has no prompt")
    return prompt


def _size(inputs: Mapping[str, Any]) -> str:
    """The still's pixel size, refused when the vendor does not render it."""
    size = inputs.get("size", SIZES[0])
    if size not in SIZES:
        raise ValueError(f"unknown size {size!r}: one of {', '.join(SIZES)}")
    return str(size)


def _cost(count: int) -> dict[str, Any]:
    """The cost estimate for this many stills, from the inputs alone."""
    return {
        "model": MODEL,
        "units": count,
        "unit": str(COST["unit"]),
        "amount": round(count * float(COST["amount"]), 4),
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


def _secret_env() -> str:
    """The environment variable the secrets store maps this key to."""
    return "FACET_SECRET_" + SECRET_NAME.upper().replace("-", "_")


def _missing() -> list[str]:
    """The missing key as its fix, naming it without ever reading its value."""
    if _secret_env() in os.environ:
        return []
    return [f"secret {SECRET_NAME} is not set; run facet auth login byok-image"]


@runner.verb("dry-run")
def dry_run(req: Request) -> dict[str, Any]:
    inputs = dict(req.inputs)
    prompt = _prompt(inputs)
    _model(inputs)
    size = _size(inputs)
    count = _count(inputs)
    rendered = {
        "prompt": prompt,
        "model": MODEL,
        "size": size,
        "images": count,
        "account": UNREAD_ACCOUNT,
        "warnings": [],
        "cost": _cost(count),
    }
    group = [
        *_missing(),
        "paid generation on your own key; local models stay the default",
        "the dry run makes no network call and reads no key",
    ]
    return {"images": [rendered], "warnings": group}


def _stills(payload: Any) -> list[bytes]:
    """The PNG bytes of every still the vendor answers, in order."""
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("the vendor answered no stills")
    stills = []
    for position, item in enumerate(payload["data"], start=1):
        if not isinstance(item, dict) or not isinstance(item.get("b64_json"), str):
            raise ValueError(f"still {position}: the vendor answered no image")
        try:
            stills.append(base64.b64decode(item["b64_json"]))
        except ValueError:
            raise ValueError(f"still {position}: the vendor answered no image") from None
    if not stills:
        raise ValueError("the vendor answered no stills")
    return stills


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    inputs = dict(req.inputs)
    prompt = _prompt(inputs)
    _model(inputs)
    size = _size(inputs)
    count = _count(inputs)
    try:
        key = secret(SECRET_NAME)
    except KeyError:
        raise ValueError(
            f"secret {SECRET_NAME} is not set; run facet auth login byok-image"
        ) from None
    payload = _post_json(
        ENDPOINT, key, {"model": MODEL, "prompt": prompt, "n": count, "size": size}
    )
    names = []
    for position, still in enumerate(_stills(payload)[:count], start=1):
        name = f"still-{position}.png"
        (req.out_dir / name).write_bytes(still)
        names.append(name)
    return {
        "tool": _tool(),
        "image": {
            "provider": PROVIDER,
            "model": MODEL,
            "state": "generated",
            "files": names,
            "cost": _cost(count),
        },
    }


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    receipt = req.post.get("image")
    if not isinstance(receipt, dict):
        raise ValueError("the receipt names no image")
    inputs = dict(req.inputs)
    if receipt.get("model") != _model(inputs):
        raise ValueError("the receipt holds another model")
    if receipt.get("cost") != _cost(_count(inputs)):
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
    image = receipt.get("image")
    if not isinstance(image, dict):
        raise ValueError("the receipt holds another image")
    files = image.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError("the receipt names no files")
    names = [str(name) for name in files]
    summary = f"{len(names)} stills on {PROVIDER} {MODEL}, generated"[:160]
    data = {
        "preview": 1,
        "kind": "image",
        "summary": summary,
        "provider": PROVIDER,
        "model": MODEL,
        "cost_estimate": image.get("cost"),
        "images": names,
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
            f"secret {SECRET_NAME} is not set; run facet auth login byok-image",
        )
    return _check(SECRET_NAME, True, f"{SECRET_NAME} is stored")


def _doctor_session() -> dict[str, Any]:
    """The vendor answers with the stored key, or the failure names the fix."""
    try:
        key = secret(SECRET_NAME)
    except KeyError as exc:
        return _check("session", False, str(exc), str(exc))
    try:
        request = urllib.request.Request(MODELS_ENDPOINT, headers=_headers(key))
        with urllib.request.urlopen(request) as response:
            response.read()
    except urllib.error.URLError:
        return _check(
            "session",
            False,
            "the vendor refused the key",
            "run facet auth login byok-image",
        )
    return _check("session", True, f"the vendor answers for {PROVIDER}")


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [_check("imports", True, "urllib answers"), _doctor_secret()]
    if req.depth == "full":
        checks.append(_doctor_session())
    return {"checks": checks}


runner.main()
