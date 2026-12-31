"""The acestep model tiers: the 2B turbo default and the 4B XL DiT.

Pure functions only, so the manifest tests and the runner share one
source of truth without importing the runner's heavy SDK.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: The tier a piece runs on when it names none.
DEFAULT_TIER = "2b"
#: Tier name -> (KSampler steps, KSampler cfg) the ace15 flow runs with.
TIER_STEPS_CFG = {"2b": (8, 1), "xl": (12, 7)}
#: Free VRAM the XL tier needs, in whole gigabytes; the 8 GB lab is below it.
XL_MIN_VRAM_GB = 12
MIB_PER_GIB = 1024


def tier_of(params: Mapping[str, Any]) -> str:
    """The piece's tier, defaulting to ``2b``; an unknown name is refused."""
    raw = params.get("tier", DEFAULT_TIER)
    if raw is None:
        return DEFAULT_TIER
    tier = str(raw)
    if tier not in TIER_STEPS_CFG:
        raise ValueError(f"unknown tier {tier!r}: expected one of {sorted(TIER_STEPS_CFG)}")
    return tier


def steps_cfg(tier: str) -> tuple[int, int]:
    """The ``(steps, cfg)`` the ace15 flow runs with for ``tier``."""
    return TIER_STEPS_CFG[tier_of({"tier": tier})]


def vram_ok(free_mib: int, tier: str) -> bool:
    """True when ``free_mib`` of free VRAM runs ``tier``: the XL tier needs
    at least 12 GB, the 2B tier runs wherever the package runs."""
    if tier_of({"tier": tier}) != "xl":
        return True
    return free_mib >= XL_MIN_VRAM_GB * MIB_PER_GIB
