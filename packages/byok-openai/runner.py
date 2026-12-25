"""The byok-openai package runner: paid stills with your own OpenAI key.

Five verbs on the runner SDK. ``dry-run`` sends nothing: it quotes the cost
from ``prices.toml`` and the inputs alone, names the missing secret and
reads no key. ``run`` reads the stored key, calls the OpenAI image endpoint
once, and returns each saved PNG still as one ``image`` asset with its cost
estimate and the token usage the response reports. ``verify`` re-opens each
asset as a PNG of the size the inputs name. ``preview`` writes
``<asset>.preview.json`` in the image preview schema. ``doctor`` checks the
secret at ``quick`` and asks OpenAI, with a free models listing, whether the
key works at ``full``.

The key travels in one place only: this runner's own HTTPS Authorization
header. It never appears in assets, params, previews, raw answers, logs,
plans or errors.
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
from openai_controls import (
    Controls,
    image_quote,
    png_size,
    read_controls,
    record,
    token_usage,
)

runner = Runner()

#: The vendor this adapter bills, as receipts and previews name it.
PROVIDER = "OpenAI"
#: The paid model and render quality the inputs default to.
DEFAULT_MODEL = "gpt-image-2.5-flare"
DEFAULT_QUALITY = "medium"
#: The sizes the vendor renders; the price table carries each one.
SIZES = ("1024x1024", "1536x1024", "1024x1536")
DEFAULT_SIZE = SIZES[0]
#: The asset constants: the MIME of every still, the seed it carries (a fixed 0),
#: the verifier's name, and the PNG signature with the bytes its IHDR header needs.
MIME_TYPE = "image/png"
SEED = 0
VERIFIER = "byok-openai"
#: The most stills one call renders.
MAX_IMAGES = 4
#: Where the key is read from: the secrets store, never the environment directly.
SECRET_NAME = "byok-openai-api-key"
#: What the dry run names as the account: it sends nothing, so it reads none.
UNREAD_ACCOUNT = "(not set)"
#: The vendor's generation endpoint; the key rides its Authorization header.
ENDPOINT = "https://api.openai.com/v1/images/generations"
#: The vendor's edit endpoint: the request goes here when reference images are sent.
EDITS_ENDPOINT = "https://api.openai.com/v1/images/edits"
#: The vendor's key check; a GET that bills nothing.
MODELS_ENDPOINT = "https://api.openai.com/v1/models"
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
CONNECT_COMMAND = "run facet auth login byok-openai to store it"
#: What a timed-out or dropped generation may cost; said in every such error.
MAY_BE_CHARGED = "the generation may still have been charged; the package does not retry on its own"
#: What a paid answer with no readable still may cost; said with the saved file.
PROBABLY_CHARGED = "the generation was probably charged"
#: The file a paid answer with no readable still is saved as, beside the piece;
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
OPENAI_NO_CREDIT = (
    "The vendor reports that your OpenAI account has no credit left. "
    "Add credit at https://platform.openai.com/settings/organization/billing/ and run again."
)
OPENAI_TOO_MANY = "OpenAI says there are too many requests. Wait {seconds} seconds and run again."
OPENAI_REFUSED_KEY = "OpenAI refused the key. Renew it with `facet auth` and run again."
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
    """The validated inputs one call needs: the prompt and what it bills."""

    prompt: str
    model: str
    quality: str
    size: str
    count: int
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


def _qualities() -> tuple[str, ...]:
    """The render qualities the price table quotes for the default model."""
    return tuple(_prices()["models"][DEFAULT_MODEL])


def _model(inputs: Mapping[str, Any]) -> str:
    """The paid model the piece names, refused when the price table lacks it."""
    model = inputs.get("model", DEFAULT_MODEL)
    if model not in _models():
        raise ValueError(f"unknown model {model!r}: this adapter quotes {', '.join(_models())}")
    return str(model)


def _quality(inputs: Mapping[str, Any]) -> str:
    """The render quality, refused when the price table does not quote it."""
    quality = inputs.get("quality", DEFAULT_QUALITY)
    if quality not in _qualities():
        raise ValueError(f"unknown quality {quality!r}: one of {', '.join(_qualities())}")
    return str(quality)


def _size(inputs: Mapping[str, Any]) -> str:
    """The still's pixel size, refused when the vendor does not render it."""
    size = inputs.get("size", DEFAULT_SIZE)
    if size not in SIZES:
        raise ValueError(f"unknown size {size!r}: one of {', '.join(SIZES)}")
    return str(size)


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


def _plan(inputs: Mapping[str, Any], piece_dir: Path) -> _Plan:
    """The validated inputs and controls; every refusal names what to fix, before any call."""
    return _Plan(
        _prompt(inputs),
        _model(inputs),
        _quality(inputs),
        _size(inputs),
        _count(inputs),
        read_controls(inputs, piece_dir, _prices()),
    )


def _price(model: str, quality: str, size: str) -> float:
    """The output cost of one still, from the price table alone."""
    return float(_prices()["models"][model][quality][size])


def _cost(model: str, quality: str, size: str, count: int) -> dict[str, Any]:
    """The cost estimate for this many stills, from the price table and inputs."""
    prices = _prices()
    return {
        "model": model,
        "quality": quality,
        "size": size,
        "units": count,
        "unit": str(prices["unit"]),
        "amount": round(count * _price(model, quality, size), 6),
        "currency": str(prices["currency"]),
        "basis": "estimate",
        "price_date": str(prices["price_date"]),
    }


def _cost_of(plan: _Plan) -> dict[str, Any]:
    """The cost estimate of one validated plan."""
    return _cost(plan.model, plan.quality, plan.size, plan.count)


def _quote(plan: _Plan) -> dict[str, Any]:
    """The dry-run quote for every still asked: the estimate run stores per asset."""
    cost = _cost_of(plan)
    basis = (
        f"prices.toml, price date {_prices()['price_date']}; estimate for "
        f"{plan.count} still(s), no key or network; input tokens are billed on top"
    )
    if plan.controls.references:
        basis += "; " + image_quote(_prices())
    return {"amount": cost["amount"], "currency": cost["currency"], "basis": basis}


def _headers(key: str) -> dict[str, str]:
    """The request headers: the key rides Authorization and nothing else."""
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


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


def _openai_sentence(status: int, fields: _Fields, retry: int) -> str:
    """The OpenAI refusal sentence for the status and fields; the first matching case wins."""
    code = fields.code.lower()
    message = fields.message.lower()
    if status == HTTP_PAYMENT_REQUIRED or (
        status == HTTP_RATE_LIMITED and (code == "insufficient_quota" or "no credits" in message)
    ):
        return OPENAI_NO_CREDIT
    if status == HTTP_RATE_LIMITED:
        return OPENAI_TOO_MANY.format(seconds=retry)
    if status in (HTTP_UNAUTHORIZED, HTTP_FORBIDDEN):
        return OPENAI_REFUSED_KEY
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
    sentence = _openai_sentence(status, fields, _retry_seconds(retry_after))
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
    text = f"the vendor answered HTTP {exc.code}"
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
        "quality": plan.quality,
        "size": plan.size,
        "images": plan.count,
        "account": UNREAD_ACCOUNT,
        "warnings": [],
        "cost": _cost_of(plan),
    }
    group = [
        *_missing(),
        "paid generation on your own OpenAI key, billed to your OpenAI account; experimental",
        "local models stay the default",
        "the dry run makes no network call and reads no key",
    ]
    return {"images": [rendered], "warnings": group, "quote": _quote(plan)}


def _stills(payload: Any) -> list[bytes]:
    """The PNG bytes of every still the vendor answers, in order."""
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("the answer holds no stills")
    stills = []
    for position, item in enumerate(payload["data"], start=1):
        if not isinstance(item, dict) or not isinstance(item.get("b64_json"), str):
            raise ValueError(f"still {position} holds no image")
        try:
            still = base64.b64decode(item["b64_json"], validate=True)
        except ValueError:
            raise ValueError(f"still {position} does not decode") from None
        if png_size(still) is None:
            raise ValueError(f"still {position} is not a PNG")
        stills.append(still)
    if not stills:
        raise ValueError("the answer holds no stills")
    return stills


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


def _answer_stills(piece_dir: Path, raw: bytes, key: str) -> tuple[list[bytes], Any]:
    """The stills and the parsed answer; a paid answer with no still is saved raw."""
    try:
        payload = _parse(raw)
        return _stills(payload), payload
    except ValueError as exc:
        reason = str(exc)
    saved = _raw_file(piece_dir, raw, key)
    raise RunFailedError(
        f"the vendor answered no image ({reason}); {PROBABLY_CHARGED}; raw answer saved as {saved}"
    )


def _usage(payload: Any) -> dict[str, Any] | None:
    """The token usage the vendor reports, or none when it reports none."""
    usage = payload.get("usage") if isinstance(payload, dict) else None
    return usage if isinstance(usage, dict) else None


def _asset(plan: _Plan, position: int, data: bytes, usage: dict[str, Any] | None) -> dict[str, Any]:
    """The asset record of one saved still: its size, cost estimate, usage and the controls used."""
    width, height = png_size(data) or (0, 0)
    name = f"still-{position}"
    params: dict[str, Any] = {
        "provider": PROVIDER,
        "model": plan.model,
        "quality": plan.quality,
        "size": plan.size,
        "state": "generated",
        "cost": _cost(plan.model, plan.quality, plan.size, 1),
        "prompt": plan.prompt,
    }
    params.update(record(plan.controls))
    if usage is not None:
        params["usage"] = usage
        tokens = token_usage(usage)
        if tokens:
            params["token_usage"] = tokens
    return {
        "file": f"{name}.png",
        "name": name,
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


def _generation_body(plan: _Plan) -> dict[str, Any]:
    """The generations body today's runner sends, key order included."""
    return {
        "model": plan.model,
        "prompt": plan.prompt,
        "n": plan.count,
        "size": plan.size,
        "quality": plan.quality,
    }


def _edit_body(plan: _Plan) -> dict[str, Any]:
    """The edits body: the references in order, then the mask and background when set."""
    body: dict[str, Any] = {
        "model": plan.model,
        "prompt": plan.prompt,
        "quality": plan.quality,
        "size": plan.size,
        "n": plan.count,
        "images": [{"image_url": image.url} for image in plan.controls.references],
    }
    if plan.controls.background is not None:
        body["background"] = plan.controls.background
    if plan.controls.mask is not None:
        body["mask"] = {"image_url": plan.controls.mask.url}
    return body


def _endpoint_and_body(plan: _Plan) -> tuple[str, dict[str, Any]]:
    """The endpoint and body the controls call for; no control keeps today's request exactly."""
    if plan.controls.references:
        return EDITS_ENDPOINT, _edit_body(plan)
    body = _generation_body(plan)
    if plan.controls.background is not None:
        body["background"] = plan.controls.background
    return ENDPOINT, body


def _run(req: Request) -> dict[str, Any]:
    plan = _plan(dict(req.inputs), req.piece_dir)
    key = _stored_key()
    url, body = _endpoint_and_body(plan)
    raw = _post_json(url, key, body)
    stills, payload = _answer_stills(req.piece_dir, raw, key)
    usage = _usage(payload)
    assets = []
    for position, still in enumerate(stills[: plan.count], start=1):
        name = f"still-{position}.png"
        (req.out_dir / name).write_bytes(still)
        assets.append(_asset(plan, position, still, usage))
    return {"tool": _tool(), "assets": assets}


def _thresholds() -> dict[str, float]:
    """The verify thresholds the manifest declares for the generate capability."""
    verify = _manifest()["capabilities"]["generate"]["verify"]
    return {str(key): float(value) for key, value in verify["thresholds"].items()}


def _verify_asset(path: Path) -> dict[str, Any]:
    """The still is a PNG at one of the sizes the vendor renders, above the declared minimum."""
    thresholds = _thresholds()
    try:
        measured = png_size(path.read_bytes())
    except OSError:
        measured = None
    metrics: dict[str, Any] = {"format": "PNG" if measured is not None else "unknown"}
    passed = False
    if measured is not None:
        metrics["width"], metrics["height"] = measured
        passed = measured in _rendered_sizes() and min(measured) >= thresholds["side_min"]
    return {
        "file": path.name,
        "passed": passed,
        "metrics": metrics,
        "thresholds": thresholds,
        "verifier": VERIFIER,
    }


def _rendered_sizes() -> set[tuple[int, int]]:
    """The pixel sizes the vendor renders, from the SIZES the runner names."""
    return {tuple(int(part) for part in size.split("x")) for size in SIZES}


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
    name = path.stem
    return {
        "preview": 1,
        "kind": "image",
        "summary": f"{name} · {width}×{height} · {PROVIDER} generated"[:160],
        "name": name,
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
    """What the vendor's answer to the free key check means: (ok, detail, fix).

    The body is only searched for the quota code; it is never printed.
    """
    if status == HTTP_OK:
        return True, f"the key works for {PROVIDER}", ""
    if status == HTTP_UNAUTHORIZED:
        return (
            False,
            "the key is wrong or revoked",
            "create a new key under API keys on the OpenAI platform; then " + CONNECT_COMMAND,
        )
    if status == HTTP_FORBIDDEN:
        return (
            False,
            "API Organization Verification is missing",
            "complete API Organization Verification in the OpenAI platform settings, then retry",
        )
    if status == HTTP_RATE_LIMITED or "insufficient_quota" in body:
        return (
            False,
            "billing is missing or the credits are used up",
            "add a payment method and credits under Billing on the OpenAI platform",
        )
    return (
        False,
        f"OpenAI answered HTTP {status}",
        "retry later; if it persists, check the key under API keys on the OpenAI platform",
    )


def _error_body(exc: urllib.error.HTTPError) -> str:
    """The error body the vendor sent, or nothing when it cannot be read."""
    try:
        return exc.read().decode("utf-8", "replace")
    except (OSError, http.client.HTTPException):
        return ""


def _probe(key: str) -> tuple[int | None, str]:
    """The status and body of the free key check; no status when unreachable."""
    request = urllib.request.Request(MODELS_ENDPOINT, headers=_headers(key))
    try:
        with urllib.request.urlopen(request, timeout=CHECK_TIMEOUT) as response:
            response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, _error_body(exc)
    except (OSError, http.client.HTTPException):
        return None, ""
    return HTTP_OK, ""


def _doctor_session() -> dict[str, Any]:
    """Whether OpenAI accepts the stored key, with the fix for each refusal."""
    try:
        key = secret(SECRET_NAME)
    except KeyError as exc:
        return _check("session", False, str(exc), str(exc))
    status, body = _probe(key)
    if status is None:
        return _check(
            "session",
            False,
            "could not reach OpenAI",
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
