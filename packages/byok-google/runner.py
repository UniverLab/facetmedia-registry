"""The byok-google package runner: paid stills with your own Google key.

Five verbs on the runner SDK. ``dry-run`` sends nothing: it quotes the cost
from ``prices.toml`` and the inputs alone, names the missing secret and
reads no key. ``run`` reads the stored key, calls the Gemini Interactions
endpoint once, saves the image beside the piece and answers the receipt's
``image`` object, with the usage the response reports. ``verify`` checks the
receipt file exists and the receipt's model, size and cost match the inputs.
``preview`` writes the generic preview beside the receipt. ``doctor`` checks
the secret at ``quick`` and asks Google, with a free models listing, whether
the key works at ``full``.

The key travels in one place only: the ``x-goog-api-key`` header of this
runner's own HTTPS calls. It never appears in the URL, receipts, previews,
logs, plans or errors.
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import sys
import tomllib
import urllib.error
import urllib.request
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

from facet_runner_sdk import Request, Runner, secret

runner = Runner()

#: The vendor this adapter bills, as receipts and previews name it.
PROVIDER = "Google"
#: The paid model and image size the inputs default to.
DEFAULT_MODEL = "gemini-nano-banana-3"
DEFAULT_SIZE = "1K"
#: The sizes the vendor may render; each model offers only some of them.
SIZES = ("0.5K", "1K", "2K", "4K", "8K")
#: Where the key is read from: the secrets store, never the environment directly.
SECRET_NAME = "byok-google-api-key"
#: What the dry run names as the account: it sends nothing, so it reads none.
UNREAD_ACCOUNT = "(not set)"
#: The vendor's generation endpoint; the key rides the x-goog-api-key header.
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"
#: The vendor's key check; a GET that generates nothing and bills nothing.
MODELS_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models"
#: The Interactions API revision the request names.
API_REVISION = "2026-05-20"
#: The image format the request asks for and the file the run saves.
MIME_TYPE = "image/png"
IMAGE_FILE = "image-1.png"
#: The vendor statuses the runner tells apart.
HTTP_OK = 200
HTTP_BAD_REQUEST = 400
HTTP_UNAUTHORIZED = 401
HTTP_FORBIDDEN = 403
HTTP_RATE_LIMITED = 429
HTTP_SERVER_ERROR = 500
#: Seconds one generation may take before the call gives up.
GENERATE_TIMEOUT = 300
#: Seconds the free key check may take.
CHECK_TIMEOUT = 30
#: The price table, read beside this runner; the manifest names it.
PRICES_FILE = Path(__file__).resolve().parent / "prices.toml"
#: The command that stores the key, named in every fix.
CONNECT_COMMAND = "run facet auth login byok-google to store it"
#: What a timed-out or dropped generation may cost; said in every such error.
MAY_BE_CHARGED = "the generation may still have been charged; the package does not retry on its own"
#: What a paid answer with no readable image may cost; said with the saved file.
PROBABLY_CHARGED = "the generation was probably charged"
#: The file a paid answer with no readable image is saved as, beside the piece.
RAW_FILE = "raw-answer.json"
#: What replaces the key wherever a raw answer or a provider message is kept.
KEY_REMOVED = "[key removed]"
#: The longest provider error message an error may quote, in characters.
MESSAGE_LIMIT = 200


class _Plan(NamedTuple):
    """The validated inputs one call needs: the prompt, the model and the size."""

    prompt: str
    model: str
    size: str


@lru_cache(maxsize=1)
def _prices() -> dict[str, Any]:
    """The parsed price table, read once from the package's prices.toml."""
    return tomllib.loads(PRICES_FILE.read_text(encoding="utf-8"))


def _manifest() -> dict[str, Any]:
    """The parsed package.toml, for the tool identity."""
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _tool() -> dict[str, str]:
    manifest = _manifest()
    return {"name": str(manifest["tool_name"]), "version": str(manifest["version"])}


def _models() -> tuple[str, ...]:
    """The models the price table quotes, the only ones this adapter renders."""
    return tuple(_prices()["models"])


def _sizes(model: str) -> tuple[str, ...]:
    """The sizes the price table quotes for one model."""
    return tuple(_prices()["models"][model])


def _model(inputs: Mapping[str, Any]) -> str:
    """The paid model the piece names, refused when the price table lacks it."""
    model = inputs.get("model", DEFAULT_MODEL)
    if model not in _models():
        raise ValueError(f"unknown model {model!r}: this adapter quotes {', '.join(_models())}")
    return str(model)


def _size(inputs: Mapping[str, Any], model: str) -> str:
    """The image size, refused when the vendor lacks it or this model does not offer it."""
    size = inputs.get("size", DEFAULT_SIZE)
    if size not in SIZES:
        raise ValueError(f"unknown size {size!r}: one of {', '.join(SIZES)}")
    if size not in _sizes(model):
        raise ValueError(f"{model} does not render {size}: one of {', '.join(_sizes(model))}")
    return str(size)


def _prompt(inputs: Mapping[str, Any]) -> str:
    """The scene the piece describes, refused when it is empty."""
    prompt = inputs.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("the piece has no prompt")
    return prompt


def _plan(inputs: Mapping[str, Any]) -> _Plan:
    """The validated inputs; every refusal names what to fix."""
    model = _model(inputs)
    return _Plan(_prompt(inputs), model, _size(inputs, model))


def _price(model: str, size: str) -> float:
    """The output cost of one image, from the price table alone."""
    return float(_prices()["models"][model][size])


def _cost(model: str, size: str) -> dict[str, Any]:
    """The cost estimate of one image, from the price table and the inputs."""
    prices = _prices()
    return {
        "model": model,
        "size": size,
        "units": 1,
        "unit": str(prices["unit"]),
        "amount": round(_price(model, size), 6),
        "currency": str(prices["currency"]),
        "basis": "estimate",
        "price_date": str(prices["price_date"]),
    }


def _cost_of(plan: _Plan) -> dict[str, Any]:
    """The cost estimate of one validated plan."""
    return _cost(plan.model, plan.size)


def _headers(key: str) -> dict[str, str]:
    """The generation headers: the key rides x-goog-api-key and nothing else secret."""
    return {
        "x-goog-api-key": key,
        "Api-Revision": API_REVISION,
        "Content-Type": "application/json",
    }


def _body(plan: _Plan) -> dict[str, Any]:
    """The Interactions request: one text input and the image format it asks for."""
    return {
        "model": plan.model,
        "input": [{"type": "text", "text": plan.prompt}],
        "response_format": {"type": "image", "mime_type": MIME_TYPE, "image_size": plan.size},
    }


def _parse(raw: bytes) -> Any:
    """The JSON body the vendor answered, refused when it is not JSON."""
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        raise ValueError("the answer is not JSON") from None


def _error_bytes(exc: urllib.error.HTTPError) -> bytes:
    """The error body the vendor sent, or nothing when it cannot be read."""
    try:
        return exc.read()
    except (OSError, http.client.HTTPException):
        return b""


def _error_text(raw: bytes) -> str:
    """The provider's error.message when its error body has one, else the raw text."""
    text = raw.decode("utf-8", "replace")
    try:
        parsed = json.loads(text)
    except ValueError:
        return text
    error = parsed.get("error") if isinstance(parsed, dict) else None
    message = error.get("message") if isinstance(error, dict) else None
    return message if isinstance(message, str) else text


def _provider_message(raw: bytes, key: str) -> str:
    """The provider's message, one line, with the key removed and a fixed length cap."""
    scrubbed = " ".join(_error_text(raw).split()).replace(key, KEY_REMOVED)
    if len(scrubbed) > MESSAGE_LIMIT:
        return scrubbed[:MESSAGE_LIMIT] + "..."
    return scrubbed


def _http_failure(exc: urllib.error.HTTPError, key: str) -> ValueError:
    """The refusal for one HTTP error; a 5xx may still have been charged."""
    message = _provider_message(_error_bytes(exc), key)
    text = f"Google answered HTTP {exc.code}"
    if message:
        text += f": {message}"
    if exc.code >= HTTP_SERVER_ERROR:
        text += f"; {MAY_BE_CHARGED}"
    return ValueError(text)


def _post_json(url: str, key: str, payload: dict[str, Any]) -> bytes:
    """POST a JSON payload with the key, once, answering the raw body."""
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=_headers(key))
    try:
        with urllib.request.urlopen(request, timeout=GENERATE_TIMEOUT) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        raise _http_failure(exc, key) from None
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError(
            f"the vendor call failed ({type(exc).__name__}): {MAY_BE_CHARGED}"
        ) from None


def _secret_env() -> str:
    """The environment variable the secrets store maps this key to."""
    return "FACET_SECRET_" + SECRET_NAME.upper().replace("-", "_")


def _missing() -> list[str]:
    """The missing key as its fix, naming it without ever reading its value."""
    if _secret_env() in os.environ:
        return []
    return [f"secret {SECRET_NAME} is not set; {CONNECT_COMMAND}"]


def _stored_key() -> str:
    """The stored key, refused with its fix when the store has none."""
    try:
        return secret(SECRET_NAME)
    except KeyError:
        raise ValueError(f"secret {SECRET_NAME} is not set; {CONNECT_COMMAND}") from None


@runner.verb("dry-run")
def dry_run(req: Request) -> dict[str, Any]:
    plan = _plan(dict(req.inputs))
    rendered = {
        "prompt": plan.prompt,
        "model": plan.model,
        "size": plan.size,
        "images": 1,
        "account": UNREAD_ACCOUNT,
        "warnings": [],
        "cost": _cost_of(plan),
    }
    group = [
        *_missing(),
        "paid generation on your own Google key, billed to your Google account; experimental",
        "local models stay the default",
        "the dry run makes no network call and reads no key",
    ]
    return {"images": [rendered], "warnings": group}


def _model_images(payload: Any) -> list[str]:
    """The base64 data of every image the model_output steps carry, in answer order.

    Only model_output content counts: thought images are never the result.
    """
    steps = payload.get("steps") if isinstance(payload, dict) else None
    found: list[str] = []
    for step in steps if isinstance(steps, list) else []:
        content = step.get("content") if isinstance(step, dict) else None
        if not isinstance(step, dict) or step.get("type") != "model_output":
            continue
        for item in content if isinstance(content, list) else []:
            data = item.get("data") if isinstance(item, dict) else None
            if isinstance(item, dict) and item.get("type") == "image" and isinstance(data, str):
                found.append(data)
    return found


def _last_image(payload: Any) -> bytes:
    """The PNG bytes of the answer's last model image, refused when none decodes."""
    images = _model_images(payload)
    if not images:
        raise ValueError("the answer holds no image")
    try:
        return base64.b64decode(images[-1], validate=True)
    except ValueError:
        raise ValueError("the image does not decode") from None


def _answer_image(out_dir: Path, raw: bytes, key: str) -> tuple[bytes, Any]:
    """The image bytes and the parsed answer; a paid answer with no image is saved raw."""
    try:
        payload = _parse(raw)
        return _last_image(payload), payload
    except ValueError as exc:
        reason = str(exc)
    (out_dir / RAW_FILE).write_bytes(raw.replace(key.encode("utf-8"), KEY_REMOVED.encode()))
    raise ValueError(
        f"the vendor answered no image ({reason}); {PROBABLY_CHARGED}; "
        f"raw answer saved as {RAW_FILE}"
    )


def _usage(payload: Any) -> dict[str, Any] | None:
    """The usage the vendor reports, or none when it reports none."""
    usage = payload.get("usage") if isinstance(payload, dict) else None
    return usage if isinstance(usage, dict) else None


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    plan = _plan(dict(req.inputs))
    key = _stored_key()
    raw = _post_json(ENDPOINT, key, _body(plan))
    image, payload = _answer_image(req.out_dir, raw, key)
    (req.out_dir / IMAGE_FILE).write_bytes(image)
    return {
        "tool": _tool(),
        "image": {
            "provider": PROVIDER,
            "model": plan.model,
            "size": plan.size,
            "state": "generated",
            "files": [IMAGE_FILE],
            "cost": _cost_of(plan),
            "usage": _usage(payload),
        },
    }


def _check_receipt_fields(receipt: Mapping[str, Any], plan: _Plan) -> None:
    """The receipt's model, size and cost must be the inputs' own."""
    if receipt.get("model") != plan.model:
        raise ValueError("the receipt holds another model")
    if receipt.get("size") != plan.size:
        raise ValueError("the receipt holds another size")
    cost = receipt.get("cost")
    if isinstance(cost, dict) and cost.get("basis") == "provider":
        raise ValueError(
            "the receipt calls the package's price table provider-reported; "
            "Google reports usage, not a cost"
        )
    if cost != _cost_of(plan):
        raise ValueError("the receipt holds another cost")


def _check_receipt_files(receipt: Mapping[str, Any], out_dir: Path) -> list[str]:
    """Every receipt file must exist beside the receipt; answers their names."""
    names = receipt.get("files")
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        raise ValueError("the receipt names no files")
    for name in names:
        if not (out_dir / str(name)).is_file():
            raise ValueError(f"{name} is not beside the receipt")
    return [str(name) for name in names]


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    receipt = req.post.get("image")
    if not isinstance(receipt, dict):
        raise ValueError("the receipt names no image")
    _check_receipt_fields(receipt, _plan(dict(req.inputs)))
    names = _check_receipt_files(receipt, req.out_dir)
    return {"state": "generated", "media": [{"file": name} for name in names]}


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
    summary = f"{len(names)} image on {PROVIDER} {image.get('model')}, generated"[:160]
    data = {
        "preview": 1,
        "kind": "image",
        "summary": summary,
        "provider": PROVIDER,
        "model": image.get("model"),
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
            f"secret {SECRET_NAME} is not set; {CONNECT_COMMAND}",
        )
    return _check(SECRET_NAME, True, f"{SECRET_NAME} is stored")


def _session_outcome(status: int, body: str) -> tuple[bool, str, str]:
    """What Google's answer to the free key check means: (ok, detail, fix).

    The body is only searched for the billing word; it is never printed.
    """
    if status == HTTP_OK:
        return True, f"the key works for {PROVIDER} Gemini", ""
    if status in (HTTP_BAD_REQUEST, HTTP_UNAUTHORIZED):
        return (
            False,
            "the key is wrong or revoked",
            "create a new key with Create API key in Google AI Studio; then " + CONNECT_COMMAND,
        )
    if status == HTTP_FORBIDDEN and "billing" in body.lower():
        return (
            False,
            "billing is missing",
            "set up billing under Set up billing in Google AI Studio, then retry the doctor",
        )
    if status == HTTP_FORBIDDEN:
        return (
            False,
            "the key is rejected",
            "create a new key with Create API key in Google AI Studio; an unrestricted "
            "standard key is rejected",
        )
    if status == HTTP_RATE_LIMITED:
        return (
            False,
            "the spend cap or the quota is reached",
            "raise the Monthly spend cap under Spend, Edit spend cap, or wait for the quota",
        )
    return (
        False,
        f"Google answered HTTP {status}",
        "retry later; if it persists, check the key in Google AI Studio",
    )


def _error_body(exc: urllib.error.HTTPError) -> str:
    """The error body the vendor sent, or nothing when it cannot be read."""
    try:
        return exc.read().decode("utf-8", "replace")
    except (OSError, http.client.HTTPException):
        return ""


def _probe(key: str) -> tuple[int | None, str]:
    """The status and body of the free key check; no status when unreachable."""
    request = urllib.request.Request(MODELS_ENDPOINT, headers={"x-goog-api-key": key})
    try:
        with urllib.request.urlopen(request, timeout=CHECK_TIMEOUT) as response:
            response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, _error_body(exc)
    except (OSError, http.client.HTTPException):
        return None, ""
    return HTTP_OK, ""


def _doctor_session() -> dict[str, Any]:
    """Whether Google accepts the stored key, with the fix for each refusal."""
    try:
        key = secret(SECRET_NAME)
    except KeyError as exc:
        return _check("session", False, str(exc), str(exc))
    status, body = _probe(key)
    if status is None:
        return _check(
            "session",
            False,
            "could not reach Google",
            "check the network connection and retry the doctor",
        )
    ok, detail, fix = _session_outcome(status, body)
    return _check("session", ok, detail, fix)


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [_check("imports", True, "urllib answers"), _doctor_secret()]
    if req.depth == "full":
        checks.append(_doctor_session())
    return {"checks": checks}


runner.main()
