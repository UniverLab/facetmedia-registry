"""The byok-google package runner: paid stills with your own Google key.

Five verbs on the runner SDK. ``dry-run`` sends nothing: it quotes the cost
from ``prices.toml`` and the inputs alone, names the missing secret and
reads no key. ``run`` reads the stored key, calls the Gemini Interactions
endpoint once, and returns the saved PNG as one ``image`` asset with its
cost estimate and the usage the response reports. ``verify`` re-opens each
asset as a PNG. ``preview`` writes ``<asset>.preview.json`` in the image
preview schema. ``doctor`` checks the secret at ``quick`` and asks Google,
with a free models listing, whether the key works at ``full``.

The key travels in one place only: the ``x-goog-api-key`` header of this
runner's own HTTPS calls. It never appears in the URL, assets, params,
previews, raw answers, logs, plans or errors.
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

from controls import (
    TOKENS_PER_IMAGE,
    Controls,
    body_extras,
    format_extras,
    image_count,
    parts,
    png_size,
    read_controls,
    record,
)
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
#: The asset's base name, the seed the still carries (a fixed 0) and the verifier.
ASSET_NAME = "image-1"
SEED = 0
VERIFIER = "byok-google"
#: The vendor statuses the runner tells apart.
HTTP_OK = 200
HTTP_BAD_REQUEST = 400
HTTP_PAYMENT_REQUIRED = 402
HTTP_UNAUTHORIZED = 401
HTTP_FORBIDDEN = 403
HTTP_RATE_LIMITED = 429
HTTP_CLIENT_ERROR_MAX = 499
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
#: The file a paid answer with no readable image is saved as, beside the piece;
#: a second unreadable answer takes raw-answer-2.json, never overwriting this one.
RAW_FILE = "raw-answer.json"
#: What replaces the key wherever a raw answer or a provider message is kept.
KEY_REMOVED = "[key removed]"
#: The longest provider error message an error may quote, in characters.
MESSAGE_LIMIT = 200
#: A run of this many key characters is hidden in a 4xx line, as KEY_MASK.
KEY_WINDOW = 6
KEY_MASK = "***"
#: The Retry-After seconds a refusal names: 60 when the header is absent or unusable.
DEFAULT_RETRY_SECONDS = 60
MAX_RETRY_SECONDS = 3600
#: The 4xx sentences, verbatim; the first matching case of each vendor's list wins.
GOOGLE_FREE_TIER = (
    "The vendor reports that this model is not available on the free tier. "
    "Billing options are at https://aistudio.google.com/rate-limit; or use another model."
)
GOOGLE_DAILY_QUOTA = (
    "The vendor reports that the daily quota for this model is used up. "
    "It resets once a day. Billing options are at https://aistudio.google.com/rate-limit."
)
GOOGLE_NO_CREDIT = (
    "The vendor reports that your Google account has no credit left. "
    "Add credit at https://aistudio.google.com/rate-limit and run again."
)
GOOGLE_TOO_MANY = "Google says there are too many requests. Wait {seconds} seconds and run again."
GOOGLE_REFUSED_KEY = "Google refused the key. Renew it with `facet auth` and run again."
OTHER_REFUSAL = "{provider} answered HTTP {code}. No image was returned."


class RunFailedError(RuntimeError):
    """A failure of a paid call or its answer: the runner exits 1, facet reports runner_failed (9).

    A ValueError would exit 2 as invalid_input, which is wrong once money may have moved.
    ``status`` is the HTTP status of a vendor refusal, or None; ``line`` is the message.
    """

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.line = message


class _Fields(NamedTuple):
    """The error.code and error.message strings of a vendor refusal; empty when absent."""

    code: str
    message: str


class _Plan(NamedTuple):
    """The validated inputs one call needs: the prompt, the model, the size and the controls."""

    prompt: str
    model: str
    size: str
    controls: Controls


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


def _plan(inputs: Mapping[str, Any], piece_dir: Path) -> _Plan:
    """The validated inputs; every refusal names what to fix."""
    model = _model(inputs)
    controls = read_controls(inputs, piece_dir, model)
    return _Plan(_prompt(inputs), model, _size(inputs, model), controls)


def _price(model: str, size: str) -> float:
    """The output cost of one image, from the price table alone."""
    return float(_prices()["models"][model][size])


def _input_rate(model: str) -> float:
    """The input price per million tokens of one model, from the price table."""
    return float(_prices()["input_per_million"][model])


def _cost(model: str, size: str, images: int = 0) -> dict[str, Any]:
    """The cost estimate of one image and its input images, from the price table and the inputs."""
    prices = _prices()
    amount = _price(model, size) + images * TOKENS_PER_IMAGE * _input_rate(model) / 1_000_000
    return {
        "model": model,
        "size": size,
        "units": 1,
        "unit": str(prices["unit"]),
        "amount": round(amount, 6),
        "currency": str(prices["currency"]),
        "basis": "estimate",
        "price_date": str(prices["price_date"]),
    }


def _cost_of(plan: _Plan) -> dict[str, Any]:
    """The cost estimate of one validated plan, its input images included."""
    return _cost(plan.model, plan.size, image_count(plan.controls))


def _quote(plan: _Plan) -> dict[str, Any]:
    """The dry-run quote: the same estimate run stores in each asset's params."""
    prices = _prices()
    if image_count(plan.controls):
        basis = (
            f"prices.toml, price date {prices['price_date']}; estimate; "
            f"{TOKENS_PER_IMAGE:,} input tokens per image; "
            "text input and thinking tokens are billed on top"
        )
    else:
        basis = (
            f"prices.toml, price date {prices['price_date']}; estimate per image, no key or network"
        )
    return {
        "amount": _cost_of(plan)["amount"],
        "currency": str(prices["currency"]),
        "basis": basis,
    }


def _headers(key: str) -> dict[str, str]:
    """The generation headers: the key rides x-goog-api-key and nothing else secret."""
    return {
        "x-goog-api-key": key,
        "Api-Revision": API_REVISION,
        "Content-Type": "application/json",
    }


def _body(plan: _Plan) -> dict[str, Any]:
    """The Interactions request: the text, then any images, and the image format it asks for.

    With no control set the request is exactly the one this adapter always sent.
    """
    response_format: dict[str, Any] = {
        "type": "image",
        "mime_type": MIME_TYPE,
        "image_size": plan.size,
        **format_extras(plan.controls),
    }
    return {
        "model": plan.model,
        "input": [{"type": "text", "text": plan.prompt}, *parts(plan.controls)],
        "response_format": response_format,
        **body_extras(plan.controls),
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


def _mask(text: str, key: str) -> str:
    """The text with the key removed and every KEY_WINDOW-long run of it hidden as KEY_MASK."""
    if not key:
        return text
    masked = text.replace(key, KEY_REMOVED)
    for start in range(len(key) - KEY_WINDOW + 1):
        masked = masked.replace(key[start : start + KEY_WINDOW], KEY_MASK)
    return masked


def _vendor_fields(raw: bytes) -> _Fields:
    """The error.code and error.message strings; any field that is missing or not text is empty."""
    try:
        parsed = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, RecursionError):
        return _Fields("", "")
    error = parsed.get("error") if isinstance(parsed, dict) else None
    if not isinstance(error, dict):
        return _Fields("", "")
    code = error.get("code")
    message = error.get("message")
    return _Fields(
        code if isinstance(code, str) else "",
        message if isinstance(message, str) else "",
    )


def _retry_seconds(value: str | None) -> int:
    """The Retry-After seconds when it is digits from 1 to 3600, else the default."""
    text = (value or "").strip()
    if text.isascii() and text.isdigit() and 1 <= int(text) <= MAX_RETRY_SECONDS:
        return int(text)
    return DEFAULT_RETRY_SECONDS


def _google_sentence(status: int, fields: _Fields, retry: int) -> str:
    """The Google refusal sentence for the status and fields; the first matching case wins."""
    message = fields.message.lower()
    if status == HTTP_RATE_LIMITED and "limit: 0" in message:
        return GOOGLE_FREE_TIER
    if status == HTTP_RATE_LIMITED and ("per day" in message or "perday" in message):
        return GOOGLE_DAILY_QUOTA
    if status == HTTP_PAYMENT_REQUIRED or (
        status == HTTP_RATE_LIMITED and "credits are depleted" in message
    ):
        return GOOGLE_NO_CREDIT
    if status == HTTP_RATE_LIMITED:
        return GOOGLE_TOO_MANY.format(seconds=retry)
    if status in (HTTP_UNAUTHORIZED, HTTP_FORBIDDEN):
        return GOOGLE_REFUSED_KEY
    return OTHER_REFUSAL.format(provider=PROVIDER, code=status)


def _one_line_message(message: str) -> str:
    """The vendor's message on one line, cut at MESSAGE_LIMIT; empty when there is none."""
    line = " ".join(message.split())
    if len(line) > MESSAGE_LIMIT:
        return line[:MESSAGE_LIMIT] + "..."
    return line


def _refusal(status: int, raw: bytes, retry_after: str | None, key: str) -> str:
    """The one-line refusal for a 4xx: the fixed sentence, then the masked vendor message if any."""
    fields = _vendor_fields(raw)
    sentence = _google_sentence(status, fields, _retry_seconds(retry_after))
    message = _one_line_message(fields.message)
    line = f"{sentence} (vendor said: {message})" if message else sentence
    return _mask(line, key)


def _retry_header(exc: urllib.error.HTTPError) -> str | None:
    """The Retry-After header of a vendor refusal, or none when it has none."""
    headers = exc.headers
    return headers.get("Retry-After") if headers is not None else None


def _http_failure(exc: urllib.error.HTTPError, key: str) -> RunFailedError:
    """The refusal for one HTTP error; a 4xx says what to do, a 5xx may still have been charged."""
    if HTTP_BAD_REQUEST <= exc.code <= HTTP_CLIENT_ERROR_MAX:
        line = _refusal(exc.code, _error_bytes(exc), _retry_header(exc), key)
        return RunFailedError(line, status=exc.code)
    message = _provider_message(_error_bytes(exc), key)
    text = f"Google answered HTTP {exc.code}"
    if message:
        text += f": {message}"
    if exc.code >= HTTP_SERVER_ERROR:
        text += f"; {MAY_BE_CHARGED}"
    return RunFailedError(text)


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
        raise RunFailedError(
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
    plan = _plan(dict(req.inputs), req.piece_dir)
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
    return {"images": [rendered], "warnings": group, "quote": _quote(plan)}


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
        image = base64.b64decode(images[-1], validate=True)
    except ValueError:
        raise ValueError("the image does not decode") from None
    if png_size(image) is None:
        raise ValueError("the image is not a PNG")
    return image


def _raw_file(piece_dir: Path, raw: bytes, key: str) -> Path:
    """Save the scrubbed raw answer under the first free name; never overwrite one."""
    scrubbed = raw.replace(key.encode("utf-8"), KEY_REMOVED.encode())
    number = 1
    while True:
        name = RAW_FILE if number == 1 else f"raw-answer-{number}.json"
        path = piece_dir / name
        try:
            with path.open("xb") as handle:
                handle.write(scrubbed)
        except FileExistsError:
            number += 1
            continue
        return path.absolute()


def _answer_image(piece_dir: Path, raw: bytes, key: str) -> tuple[bytes, Any]:
    """The PNG bytes and the parsed answer; a paid answer with no image is saved raw."""
    try:
        payload = _parse(raw)
        return _last_image(payload), payload
    except ValueError as exc:
        reason = str(exc)
    saved = _raw_file(piece_dir, raw, key)
    raise RunFailedError(
        f"the vendor answered no image ({reason}); {PROBABLY_CHARGED}; raw answer saved as {saved}"
    )


def _usage(payload: Any) -> dict[str, Any] | None:
    """The usage the vendor reports, or none when it reports none."""
    usage = payload.get("usage") if isinstance(payload, dict) else None
    return usage if isinstance(usage, dict) else None


def _asset(plan: _Plan, data: bytes, usage: dict[str, Any] | None) -> dict[str, Any]:
    """The asset record of the saved image: measured size, the cost estimate, the usage."""
    width, height = png_size(data) or (0, 0)
    params: dict[str, Any] = {
        "provider": PROVIDER,
        "model": plan.model,
        "size": plan.size,
        "state": "generated",
        "cost": _cost_of(plan),
        "prompt": plan.prompt,
        **record(plan.controls),
    }
    if usage is not None:
        params["usage"] = usage
    return {
        "file": IMAGE_FILE,
        "name": ASSET_NAME,
        "kind": "image",
        "mime": MIME_TYPE,
        "properties": {"width": width, "height": height, "format": "PNG"},
        "params": params,
        "seed": SEED,
        "inputs": [],
    }


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    """The paid generation; a 4xx refusal is one stderr line and exit 1, with no receipt."""
    try:
        return _run(req)
    except RunFailedError as exc:
        if exc.status is None or not HTTP_BAD_REQUEST <= exc.status <= HTTP_CLIENT_ERROR_MAX:
            raise
        print(f"refused: {exc.line}", file=sys.stderr)
        raise SystemExit(1) from None


def _run(req: Request) -> dict[str, Any]:
    plan = _plan(dict(req.inputs), req.piece_dir)
    key = _stored_key()
    raw = _post_json(ENDPOINT, key, _body(plan))
    image, payload = _answer_image(req.piece_dir, raw, key)
    (req.out_dir / IMAGE_FILE).write_bytes(image)
    return {"tool": _tool(), "assets": [_asset(plan, image, _usage(payload))]}


def _thresholds() -> dict[str, float]:
    """The verify thresholds the manifest declares for the generate capability."""
    verify = _manifest()["capabilities"]["generate"]["verify"]
    return {str(key): float(value) for key, value in verify["thresholds"].items()}


def _verify_asset(path: Path) -> dict[str, Any]:
    """The saved file re-opens as a PNG, and its shorter side meets the declared minimum."""
    thresholds = _thresholds()
    try:
        size = png_size(path.read_bytes())
    except OSError:
        size = None
    metrics: dict[str, Any] = {"format": "PNG" if size is not None else "unknown"}
    passed = size is not None
    if size is not None:
        metrics["width"], metrics["height"] = size
        passed = min(size) >= thresholds["side_min"]
    return {
        "file": path.name,
        "passed": passed,
        "metrics": metrics,
        "thresholds": thresholds,
        "verifier": VERIFIER,
    }


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    return {"assets": [_verify_asset(path) for path in req.assets]}


def _record_prompt(path: Path) -> str:
    """The prompt the facet record next to the image holds, or empty when there is no record."""
    record = path.with_name(path.name + ".facet.json")
    try:
        if not record.is_file():
            return ""
        parsed = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return ""
    provenance = parsed.get("provenance") if isinstance(parsed, dict) else None
    params = provenance.get("params") if isinstance(provenance, dict) else None
    prompt = params.get("prompt") if isinstance(params, dict) else None
    return prompt if isinstance(prompt, str) else ""


def _preview_data(path: Path) -> dict[str, Any]:
    """The image schema's fields, measured from the saved PNG itself."""
    data = path.read_bytes()
    measured = png_size(data)
    if measured is None:
        raise ValueError(f"{path.name} is not a PNG")
    width, height = measured
    return {
        "preview": 1,
        "kind": "image",
        "summary": f"{ASSET_NAME} · {width}×{height} · {PROVIDER} generated"[:160],
        "name": ASSET_NAME,
        "prompt": _record_prompt(path),
        "seed": SEED,
        "width": width,
        "height": height,
    }


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    entries = []
    for path in req.assets:
        name = f"{path.name}.preview.json"
        data = _preview_data(path)
        (req.out_dir / name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
        entries.append({"file": path.name, "preview": name, "images": []})
    return {"assets": entries}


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
