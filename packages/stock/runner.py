"""The stock package runner: search licensed catalogues, fetch chosen files."""

from __future__ import annotations

import hashlib
import json
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

import prepublish
import stock_client
from facet_runner_sdk import Request, Runner, secret
from stock_client import StockError

runner = Runner()

PROVIDERS = ("pexels", "pixabay")
SECRET_NAMES = {"pexels": "pexels-api-key", "pixabay": "pixabay-api-key"}
KINDS = ("video", "image", "audio")
ORIENTATIONS = ("landscape", "portrait", "square")


def _manifest() -> dict[str, Any]:
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _tool() -> dict[str, str]:
    manifest = _manifest()
    return {"name": str(manifest["tool_name"]), "version": str(manifest["version"])}


def _inputs(req: Request) -> dict[str, Any]:
    return dict(req.inputs)


def _capability(req: Request) -> str:
    capability = str(req.capability or "")
    if capability not in ("stock.search", "stock.fetch", "stock.proxy"):
        raise ValueError(
            f"unknown capability {capability!r}: expected stock.search, stock.fetch or stock.proxy"
        )
    return capability


def _query(inputs: dict[str, Any]) -> str:
    query = inputs.get("query")
    if not isinstance(query, str) or not query.strip():
        raise ValueError("the piece has no query")
    return query


def _kind(inputs: dict[str, Any]) -> str:
    kind = inputs.get("kind", "video")
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    return str(kind)


def _orientation(inputs: dict[str, Any]) -> str | None:
    orientation = inputs.get("orientation")
    if orientation is None:
        return None
    if orientation not in ORIENTATIONS:
        raise ValueError(f"orientation must be one of {', '.join(ORIENTATIONS)}")
    return str(orientation)


def _page(inputs: dict[str, Any]) -> int:
    page = inputs.get("page", 1)
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise ValueError("page must be an integer of at least 1")
    return page


def _commercial(inputs: dict[str, Any]) -> bool:
    commercial = inputs.get("commercial", False)
    if not isinstance(commercial, bool):
        raise ValueError("commercial must be true or false")
    return commercial


def _usage(inputs: dict[str, Any]) -> dict[str, bool]:
    """The pre-publish use flags: strict booleans, all defaulting to False."""
    usage = {}
    for flag in ("commercial", "network", "modify"):
        value = inputs.get(flag, False)
        if not isinstance(value, bool):
            raise ValueError(f"{flag} must be true or false")
        usage[flag] = value
    return usage


def _provider(inputs: dict[str, Any]) -> str:
    provider = inputs.get("provider")
    if provider not in PROVIDERS:
        raise ValueError(f"provider must be one of {', '.join(PROVIDERS)}")
    return str(provider)


def _remote_id(inputs: dict[str, Any]) -> str:
    remote_id = inputs.get("remote-id")
    if not isinstance(remote_id, str) or not remote_id:
        raise ValueError("the piece has no remote-id")
    return remote_id


def _url(inputs: dict[str, Any]) -> str:
    url = inputs.get("url")
    if not isinstance(url, str) or not url:
        raise ValueError("the piece has no url")
    return url


def _accepted_by(inputs: dict[str, Any]) -> str:
    accepted_by = inputs.get("accepted-by")
    if not isinstance(accepted_by, str) or not accepted_by.strip():
        raise ValueError("the piece has no accepted-by")
    return accepted_by


def _heavy_url(inputs: dict[str, Any]) -> str:
    """The heavy file URL the proxy stands in for, recorded in the ficha.

    Optional: empty when the piece only edits, and the final render then
    fails naming the missing heavy instead of guessing it.
    """
    heavy = inputs.get("heavy-url", "")
    if not isinstance(heavy, str):
        raise ValueError("heavy-url must be a string")
    return heavy


def _search_keys() -> tuple[str, str]:
    """Both catalogue keys; the first absence fails naming its variable."""
    return secret("pexels-api-key"), secret("pixabay-api-key")


def _provider_key(provider: str) -> str:
    """The one catalogue key the fetch needs; absence names its variable."""
    return secret(SECRET_NAMES[provider])


def _missing(names: list[str]) -> list[str]:
    """Each absent secret as its fix, so a dry run names what is missing."""
    absent = []
    for name in names:
        try:
            secret(name)
        except KeyError:
            absent.append(f"secret {name} is not set; run facet secret set stock {name}")
    return absent


def _check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _missing_secret(name: str) -> str | None:
    try:
        secret(name)
    except KeyError as exc:
        return str(exc)
    return None


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _asset_name(url: str, remote_id: str) -> str:
    """The file name for a download: the URL's base name, or the remote id."""
    stem = urlsplit(url).path.rsplit("/", 1)[-1]
    if not stem:
        stem = f"stock-{remote_id}"
    if "." not in stem:
        stem = f"{stem}.bin"
    return stem


def _proxy_name(url: str, remote_id: str) -> str:
    """The file name for a proxy download: the asset stem plus ``.proxy``."""
    base = _asset_name(url, remote_id)
    stem, dot, ext = base.rpartition(".")
    if not dot or not stem:
        return f"{base}.proxy.bin"
    return f"{stem}.proxy.{ext}"


def _page_url(inputs: dict[str, Any], url: str) -> str:
    """The provider page to credit: the piece's, or the file URL itself."""
    page_url = inputs.get("page-url")
    if isinstance(page_url, str) and page_url:
        return page_url
    return url


def _created() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_record(
    asset: Path,
    digest: str,
    provenance: dict[str, Any],
    license_entry: dict[str, Any],
    accepted_by: str,
    proxy: bool = False,
) -> str:
    """The asset's record beside it: sha256, provenance, licence, created.

    A proxy record carries the same licence shape plus ``proxy: true``, so
    the edit bench never loses the ficha the heavy file arrived with.
    """
    record = {
        "sha256": digest,
        "provenance": provenance,
        "license": {
            "spdx": license_entry.get("spdx"),
            "commercial_use": license_entry.get("commercial_use"),
            "redistribution": license_entry.get("redistribution"),
            "modification": license_entry.get("modification"),
            "accepted_by": accepted_by,
        },
        "created": _created(),
    }
    if proxy:
        record["proxy"] = True
    name = f"{asset.name}.facet.json"
    (asset.parent / name).write_text(
        json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
    )
    return name


def _run_search(req: Request, inputs: dict[str, Any]) -> dict[str, Any]:
    query = _query(inputs)
    kind = _kind(inputs)
    orientation = _orientation(inputs)
    page = _page(inputs)
    commercial = _commercial(inputs)
    pexels_key, pixabay_key = _search_keys()
    try:
        hits = stock_client.search(query, kind, orientation, page, pexels_key, pixabay_key)
    except StockError as exc:
        raise ValueError(f"search failed: {exc}") from exc
    if commercial:
        for hit in hits:
            try:
                stock_client.check_commercial(hit["license"], True)
            except StockError as exc:
                raise ValueError(f"search refused: {exc}") from exc
    return {"tool": _tool(), "results": hits, "count": len(hits)}


def _run_fetch(req: Request, inputs: dict[str, Any]) -> dict[str, Any]:
    provider = _provider(inputs)
    remote_id = _remote_id(inputs)
    url = _url(inputs)
    commercial = _commercial(inputs)
    accepted_by = _accepted_by(inputs)
    license_entry = stock_client.license_for(provider, url=url)
    try:
        stock_client.check_commercial(license_entry, commercial)
    except StockError as exc:
        raise ValueError(f"fetch refused: {exc}") from exc
    key = _provider_key(provider)
    try:
        data = stock_client.fetch_bytes(url, key)
    except StockError as exc:
        raise ValueError(f"fetch failed: {exc}") from exc
    name = _asset_name(url, remote_id)
    asset = req.out_dir / name
    asset.write_bytes(data)
    digest = _sha256_bytes(data)
    provenance = {
        "provider": provider,
        "remote_id": remote_id,
        "page_url": _page_url(inputs, url),
        "capability": "stock.fetch",
    }
    record_name = _write_record(asset, digest, provenance, license_entry, accepted_by)
    return {
        "tool": _tool(),
        "assets": [{"file": name}],
        "record": record_name,
        "sha256": digest,
        "license": license_entry,
    }


def _run_proxy(req: Request, inputs: dict[str, Any]) -> dict[str, Any]:
    """Download a lightweight proxy and write its ficha with the heavy URL.

    The ``url`` input is the lightweight file (the hit's ``proxy_url``); the
    ``heavy-url`` input names the heavy file the final render resolves to.
    The licence check is the same fail-closed one as the fetch.
    """
    provider = _provider(inputs)
    remote_id = _remote_id(inputs)
    url = _url(inputs)
    heavy = _heavy_url(inputs)
    commercial = _commercial(inputs)
    accepted_by = _accepted_by(inputs)
    license_entry = stock_client.license_for(provider, url=url)
    try:
        stock_client.check_commercial(license_entry, commercial)
    except StockError as exc:
        raise ValueError(f"proxy refused: {exc}") from exc
    key = _provider_key(provider)
    try:
        data = stock_client.fetch_bytes(url, key)
    except StockError as exc:
        raise ValueError(f"proxy failed: {exc}") from exc
    name = _proxy_name(url, remote_id)
    asset = req.out_dir / name
    asset.write_bytes(data)
    digest = _sha256_bytes(data)
    provenance = {
        "provider": provider,
        "remote_id": remote_id,
        "page_url": _page_url(inputs, url),
        "capability": "stock.proxy",
        "heavy_url": heavy,
    }
    record_name = _write_record(asset, digest, provenance, license_entry, accepted_by, proxy=True)
    return {
        "tool": _tool(),
        "assets": [{"file": name}],
        "record": record_name,
        "sha256": digest,
        "license": license_entry,
    }


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    inputs = _inputs(req)
    capability = _capability(req)
    if capability == "stock.search":
        return _run_search(req, inputs)
    if capability == "stock.proxy":
        return _run_proxy(req, inputs)
    return _run_fetch(req, inputs)


def _dry_post_text(inputs: dict[str, Any], capability: str) -> str:
    """The dry run's planned action as one line of text."""
    if capability == "stock.search":
        return (
            f"search stock {inputs.get('kind', 'video')} for "
            f"{inputs.get('query')!r} (page {inputs.get('page', 1)})"
        )
    if capability == "stock.proxy":
        return (
            f"fetch stock proxy {inputs.get('provider')}/{inputs.get('remote-id')} "
            f"from {inputs.get('url')}"
        )
    return (
        f"fetch stock {inputs.get('provider')}/{inputs.get('remote-id')} from {inputs.get('url')}"
    )


@runner.verb("dry-run")
def dry_run(req: Request) -> dict[str, Any]:
    capability = _capability(req)
    inputs = _inputs(req)
    if capability == "stock.search":
        _query(inputs)
        _kind(inputs)
        _orientation(inputs)
        _page(inputs)
        _commercial(inputs)
        warnings = _missing(["pexels-api-key", "pixabay-api-key"])
    else:
        _provider(inputs)
        _remote_id(inputs)
        _url(inputs)
        _commercial(inputs)
        _accepted_by(inputs)
        if capability == "stock.proxy":
            _heavy_url(inputs)
        warnings = _missing([SECRET_NAMES[_provider(inputs)]])
    post = {"text": _dry_post_text(inputs, capability), "media": [], "cost": None}
    return {"posts": [post], "warnings": warnings}


def _verify_record(asset: Path) -> dict[str, Any]:
    """One asset's record: present, shaped, and matching the asset's bytes."""
    record_path = Path(str(asset) + ".facet.json")
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return _check(
            asset.name,
            False,
            f"the record is missing or not JSON: {exc}",
            f"fetch {asset.name} again",
        )
    if not isinstance(record, dict):
        return _check(asset.name, False, "the record is not an object", "fetch again")
    for key in ("sha256", "provenance", "license"):
        if record.get(key) is None:
            return _check(asset.name, False, f"the record has no {key}", "fetch again")
    try:
        digest = _sha256_bytes(asset.read_bytes())
    except OSError as exc:
        return _check(asset.name, False, f"the asset cannot be read: {exc}", "")
    if digest != record.get("sha256"):
        return _check(asset.name, False, "the sha256 does not match the asset", "")
    return _check(asset.name, True, f"{asset.name} matches its record")


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    if not req.assets:
        return {"checks": [_check("records", True, "no assets; nothing to verify")]}
    usage = _usage(_inputs(req))
    checks = []
    for asset in req.assets:
        record_check = _verify_record(Path(asset))
        if not record_check["ok"]:
            checks.append(record_check)
            continue
        try:
            record = json.loads(Path(f"{asset}.facet.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            checks.append(
                _check(
                    Path(asset).name,
                    False,
                    f"the licence ficha cannot be read: {exc}",
                    f"fetch {Path(asset).name} again",
                )
            )
            continue
        licence = record.get("license") if isinstance(record, dict) else None
        checks.append(
            prepublish.check_asset(
                Path(asset).name,
                licence,
                usage["commercial"],
                usage["network"],
                usage["modify"],
            )
        )
    if not all(check["ok"] for check in checks):
        return {"checks": checks}
    receipt = {
        "created": _created(),
        "usage": usage,
        "checks": checks,
        "ok": True,
    }
    name = "prepublish-receipt.json"
    (req.piece_dir / name).write_text(
        json.dumps(receipt, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
    )
    return {"checks": checks, "receipt": name}


def _doctor_imports() -> dict[str, Any]:
    if not callable(stock_client.search) or not callable(stock_client.fetch_bytes):
        return _check("imports", False, "the stock client is missing", "facet pull stock")
    return _check("imports", True, "client and probe answer")


def _doctor_secrets() -> list[dict[str, Any]]:
    checks = []
    for name in ("pexels-api-key", "pixabay-api-key"):
        missing = _missing_secret(name)
        if missing is None:
            checks.append(_check(name, True, f"{name} is stored"))
        else:
            checks.append(_check(name, False, f"{name} is not stored", missing))
    return checks


def _doctor_session() -> dict[str, Any]:
    try:
        pexels_key, pixabay_key = _search_keys()
    except KeyError as exc:
        return _check("session", False, str(exc), "facet auth stock")
    try:
        hits = stock_client.search("studio", "image", None, 1, pexels_key, pixabay_key)
    except StockError as exc:
        return _check("session", False, f"catalogue check failed: {exc}", "")
    return _check("session", True, f"catalogues answer ({len(hits)} hits)")


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [_doctor_imports(), *_doctor_secrets()]
    if req.depth == "full":
        checks.append(_doctor_session())
    return {"checks": checks}


runner.main()
