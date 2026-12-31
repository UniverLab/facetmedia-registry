"""Every capability declares its discovery keys: task, tier picks, when and timing."""

from __future__ import annotations

import tomllib
from collections import Counter
from pathlib import Path

from facetmedia.registry import validate_registry
from facetmedia.registry_types import TASKS

ROOT = Path(__file__).resolve().parents[1]
SUMMARY_MAX = 120
SUMMARY_ES_MAX = 120
WHEN_MAX = 160
TIMING_MAX = 240
# Workflow capabilities that fit no task id in core: they are not offered by `facet find`.
NO_TASK = {"recipes.plan", "recipes.status"}


def _capabilities() -> dict[str, dict[str, object]]:
    found: dict[str, dict[str, object]] = {}
    for manifest in sorted((ROOT / "packages").glob("*/package.toml")):
        data = tomllib.loads(manifest.read_text(encoding="utf-8"))
        for name, body in data.get("capabilities", {}).items():
            found[f"{manifest.parent.name}.{name}"] = body
    return found


def _capability_packages() -> dict[str, str]:
    found: dict[str, str] = {}
    for manifest in sorted((ROOT / "packages").glob("*/package.toml")):
        data = tomllib.loads(manifest.read_text(encoding="utf-8"))
        for name in data.get("capabilities", {}):
            found[f"{manifest.parent.name}.{name}"] = manifest.parent.name
    return found


def _package_requirements() -> dict[str, dict[str, object]]:
    found: dict[str, dict[str, object]] = {}
    for manifest in sorted((ROOT / "packages").glob("*/package.toml")):
        data = tomllib.loads(manifest.read_text(encoding="utf-8"))
        found[manifest.parent.name] = data.get("requirements", {})
    return found


CAPS = _capabilities()
CAP_PACKAGES = _capability_packages()
REQUIREMENTS = _package_requirements()

# Core's gpu-24 line is 16 GiB of VRAM (facetmedia.introspect_find.TIER_VRAM_MIB):
# a GPU package needing at least that only runs on gpu-24, any other GPU
# package runs on gpu-8 and gpu-24, and a CPU package runs on every tier.
VRAM_GPU_24_GB = 16
TIERS = ("no-gpu", "gpu-8", "gpu-24")


def _eligible_tiers(package: str) -> set[str]:
    req = REQUIREMENTS[package]
    if not req.get("gpu"):
        return set(TIERS)
    vram = req.get("vram_gb") or 0
    assert isinstance(vram, (int, float))
    if vram >= VRAM_GPU_24_GB:
        return {"gpu-24"}
    return {"gpu-8", "gpu-24"}


def _is_paid_treated(package: str, body: dict[str, object]) -> bool:
    # Operator decision: every byok-* package ranks as paid for rule (a),
    # whatever its `paid` flag says.
    return package.startswith("byok-") or body.get("paid") is True


def _task_members() -> dict[str, list[str]]:
    by_task: dict[str, list[str]] = {}
    for cap, body in CAPS.items():
        if cap in NO_TASK:
            continue
        by_task.setdefault(str(body["task"]), []).append(cap)
    return by_task


def test_every_capability_declares_a_task_except_the_two_workflow_ids() -> None:
    for cap, body in CAPS.items():
        if cap in NO_TASK:
            assert "task" not in body, cap
        else:
            assert body.get("task") in TASKS, cap


def test_the_workflow_exemption_is_exactly_the_two_recipes_capabilities() -> None:
    assert {cap for cap in CAPS if cap.startswith("recipes.")} == NO_TASK


def test_every_summary_is_at_most_120_characters_in_both_languages() -> None:
    for cap, body in CAPS.items():
        assert 1 <= len(body["summary"]) <= SUMMARY_MAX, cap
        es = body.get("i18n", {}).get("es", {}).get("summary")
        if es is not None:
            assert 1 <= len(es) <= SUMMARY_ES_MAX, cap


def test_timing_fits_its_field_limit() -> None:
    for cap, body in CAPS.items():
        timing = body.get("timing")
        if timing is not None:
            assert 1 <= len(timing) <= TIMING_MAX, cap
        es_timing = body.get("i18n", {}).get("es", {}).get("timing")
        if es_timing is not None:
            assert 1 <= len(es_timing) <= TIMING_MAX, cap


def test_a_task_shared_by_several_capabilities_gives_each_a_when_sentence() -> None:
    members: Counter[str] = Counter(
        str(body["task"]) for cap, body in CAPS.items() if cap not in NO_TASK
    )
    for cap, body in CAPS.items():
        if cap in NO_TASK:
            continue
        if members[str(body["task"])] > 1:
            assert isinstance(body.get("when"), str) and body["when"], cap
            assert len(str(body["when"])) <= WHEN_MAX, cap
        else:
            assert "when" not in body, cap


def test_no_task_recommends_two_capabilities_for_one_tier() -> None:
    seen: dict[tuple[str, str], str] = {}
    for cap, body in CAPS.items():
        for tier in body.get("recommended", {}):
            key = (str(body["task"]), tier)
            assert key not in seen, f"{cap} and {seen[key]} both recommended for {tier}"
            seen[key] = cap


def test_every_task_recommends_at_least_one_capability() -> None:
    for task, members in _task_members().items():
        assert any(CAPS[cap].get("recommended") for cap in members), task


def test_each_runnable_task_tier_recommends_exactly_one_capability() -> None:
    for task, members in sorted(_task_members().items()):
        for tier in TIERS:
            eligible = [cap for cap in members if tier in _eligible_tiers(CAP_PACKAGES[cap])]
            picked = [cap for cap in eligible if CAPS[cap].get("recommended", {}).get(tier)]
            if not eligible:
                assert picked == [], (task, tier)
            else:
                assert len(picked) == 1, (task, tier, picked)


def test_a_paid_capability_never_beats_an_eligible_local_one() -> None:
    for task, members in sorted(_task_members().items()):
        for tier in TIERS:
            eligible = [cap for cap in members if tier in _eligible_tiers(CAP_PACKAGES[cap])]
            picked = [cap for cap in eligible if CAPS[cap].get("recommended", {}).get(tier)]
            for cap in picked:
                if _is_paid_treated(CAP_PACKAGES[cap], CAPS[cap]):
                    locals_ = [
                        other
                        for other in eligible
                        if not _is_paid_treated(CAP_PACKAGES[other], CAPS[other])
                    ]
                    assert locals_ == [], (task, tier, cap, locals_)


def test_the_registry_validates_with_the_discovery_keys() -> None:
    assert validate_registry(ROOT) == []
