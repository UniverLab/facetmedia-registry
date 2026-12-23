"""The pre-publish licence gate: contrast each asset's use against its ficha.

Fail-closed: a missing or unparsable ficha, or a licence without an SPDX
id or use flags, blocks the piece naming the asset and the restriction, so
no piece ships on a licence doubt. An all-pass run leaves a receipt JSON
beside the piece as the audit trail.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import stock_client


def _check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _name(entry: Mapping[str, Any] | None) -> str:
    if not isinstance(entry, dict):
        return "unknown"
    return str(entry.get("spdx") or entry.get("slug") or "unknown")


def _refuse(asset: str, spdx: str, label: str, verb: str) -> dict[str, Any]:
    return _check(
        asset,
        False,
        f"{asset}: {verb} refused, the {spdx} licence forbids {label}",
        "pick an asset whose licence allows it",
    )


def load_record(asset: Path) -> tuple[dict[str, Any] | None, str]:
    """One asset's ficha: the parsed record, or the refusal detail."""
    try:
        record = json.loads((asset.parent / f"{asset.name}.facet.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"{asset.name}: no licence ficha, the record is missing ({exc})"
    if not isinstance(record, dict):
        return None, f"{asset.name}: no licence ficha, the record is not an object"
    return record, ""


def check_asset(
    asset: str,
    entry: Mapping[str, Any] | None,
    commercial: bool,
    network: bool,
    modify: bool,
) -> dict[str, Any]:
    """One asset's use against its licence entry; missing entry or flags fail closed."""
    if not isinstance(entry, dict):
        return _refuse(asset, "unknown", "this use", "publish")
    if not entry.get("spdx"):
        return _check(
            asset,
            False,
            f"{asset}: no licence registered, the ficha names no SPDX",
            "fetch the asset again",
        )
    try:
        stock_client.check_usage(entry, commercial, network, modify)
    except stock_client.StockError as exc:
        return _check(asset, False, f"{asset}: {exc}", "pick an asset whose licence allows it")
    return _check(asset, True, f"{asset}: the {_name(entry)} licence allows this use")


def verify_piece(
    assets: list[str],
    usage: dict[str, bool],
    receipt_path: Path | None = None,
) -> dict[str, Any]:
    """Every asset against its ficha; an all-pass run writes the receipt."""
    commercial = usage.get("commercial", False) is True
    network = usage.get("network", False) is True
    modify = usage.get("modify", False) is True
    checks: list[dict[str, Any]] = []
    for name in assets:
        label = Path(name).name
        record, detail = load_record(Path(name))
        if record is None:
            checks.append(_check(label, False, detail, "fetch the asset again"))
            continue
        licence = record.get("license")
        if not isinstance(licence, dict) or not licence.get("spdx"):
            checks.append(
                _check(
                    label,
                    False,
                    f"{label}: no licence registered, the ficha names no SPDX",
                    "fetch the asset again",
                )
            )
            continue
        checks.append(check_asset(label, licence, commercial, network, modify))
    ok = all(check["ok"] for check in checks)
    receipt = {
        "created": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "usage": {"commercial": commercial, "network": network, "modify": modify},
        "checks": checks,
        "ok": ok,
    }
    if receipt_path is not None and ok:
        receipt_path.write_text(
            json.dumps(receipt, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
    return {"checks": checks, "receipt": receipt}
