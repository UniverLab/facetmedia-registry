"""The byok-google adapter: manifest, prices, dry run, verify, and the pages.

The dry run sends nothing and reads no key, so these tests run the runner
in-process against the stub SDK in ``byok_google_support`` and a fake
``urlopen`` that fails on any call. The expected prices are typed here from
the price date, not read from ``prices.toml``, so a wrong table cannot pass
its own tests.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import pytest
from byok_google_support import (
    CALLS,
    KEY,
    MAY_BE_CHARGED,
    PACKAGE,
    ROOT,
    RUNNER,
    SECRET_ENV,
    SECRET_NAME,
    request_for,
)

MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
CAPABILITY = MANIFEST["capabilities"]["generate"]
INPUTS = CAPABILITY["inputs"]
#: The per-image output cost, dated 2026-12-24 in prices.toml: model -> size -> USD.
PRICES: dict[str, dict[str, float]] = {
    "gemini-nano-banana-3": {"1K": 0.0336, "2K": 0.0504, "4K": 0.113, "8K": 0.3402},
    "gemini-nano-banana-2.1": {"1K": 0.0336, "2K": 0.0504, "4K": 0.113},
    "gemini-3.1-flash-lite-image": {"1K": 0.0336},
    "gemini-3.1-flash-image": {"0.5K": 0.045, "1K": 0.067, "2K": 0.101, "4K": 0.151},
}
ALL_SIZES = ("0.5K", "1K", "2K", "4K", "8K")
#: Longest obtain paragraph the secret may carry.
OBTAIN_LIMIT = 300
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200
#: The sign-in phrases the obtain text names, in the order the steps happen.
SIGN_IN_ORDER = (
    "Open Google AI Studio",
    "Create API key",
    "authorization keys",
    "Set up billing",
    "prepaid",
    "all keys stop",
    "Monthly spend cap",
    "Spend, Edit spend cap",
    "experimental",
    "10 minutes",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SECRET_ENV, raising=False)
    CALLS.clear()


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(request: Any, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the test must not reach the network")

    monkeypatch.setattr(RUNNER.urllib.request, "urlopen", _boom)


def _receipt(model: str, size: str, **changes: Any) -> dict[str, Any]:
    receipt: dict[str, Any] = {
        "provider": "Google",
        "model": model,
        "size": size,
        "state": "generated",
        "files": ["image-1.png"],
        "cost": RUNNER._cost(model, size),
        "usage": None,
    }
    receipt.update(changes)
    return receipt


def _verify(tmp_path: Path, receipt: dict[str, Any], inputs: dict[str, Any] | None = None) -> Any:
    (tmp_path / "image-1.png").write_bytes(b"\x89PNG")
    given = inputs or {"prompt": "A vice."}
    request = request_for(tmp_path, "verify", given, post={"image": receipt})
    return RUNNER.verify(request)


# The manifest: an experimental, single-key image adapter for Gemini.


def test_the_package_is_an_experimental_light_python_env() -> None:
    assert MANIFEST["name"] == "byok-google"
    assert MANIFEST["version"] == "0.6.0"
    assert MANIFEST["requires_facet"] == ">=0.1.0b5,<0.2"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["facet"] == "image"
    assert MANIFEST["experimental"] is True
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert MANIFEST["requirements"]["gpu"] is False
    assert MANIFEST["requirements"]["platforms"] == ["linux"]
    assert [entry["spdx"] for entry in MANIFEST["licenses"]] == ["MIT"]


def test_the_vendor_is_google_and_the_tool_is_named() -> None:
    assert MANIFEST["provider"] == "Google"
    assert MANIFEST["tool_name"] == "BYOK Google"


def test_the_pyproject_is_stdlib_only_and_locked() -> None:
    pyproject = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["dependencies"] == []
    assert pyproject["project"]["name"] == "facet-byok-google"
    assert (PACKAGE / "uv.lock").is_file()


def test_the_single_secret_is_required_and_links_to_ai_studio() -> None:
    secrets = MANIFEST["secrets"]
    assert [entry["name"] for entry in secrets] == [SECRET_NAME]
    entry = secrets[0]
    assert entry["required"] is True
    assert "repo" in entry["description"].lower()
    assert DESCRIPTION_MIN <= len(entry["description"]) <= DESCRIPTION_MAX
    assert "\n" not in entry["obtain"]
    assert 0 < len(entry["obtain"]) <= OBTAIN_LIMIT
    assert entry["link"] == "https://aistudio.google.com/apikey"


def test_the_sign_in_names_the_steps_in_order() -> None:
    obtain = MANIFEST["secrets"][0]["obtain"]
    positions = [obtain.index(phrase) for phrase in SIGN_IN_ORDER]
    assert positions == sorted(positions)
    assert "unrestricted standard" in obtain


def test_the_capability_is_generate_and_keeps_the_image_kind() -> None:
    assert set(MANIFEST["capabilities"]) == {"generate"}
    assert CAPABILITY["kind"] == "image"
    assert CAPABILITY["preview"] == {"viewer": "image"}
    assert CAPABILITY["i18n"]["es"]["summary"]
    assert INPUTS["prompt"]["required"] is True


def test_the_model_enum_matches_the_price_table_and_defaults_to_nano_banana_3() -> None:
    assert INPUTS["model"]["type"] == "enum"
    assert INPUTS["model"]["values"] == list(PRICES)
    assert INPUTS["model"]["default"] == "gemini-nano-banana-3"


def test_the_size_enum_covers_every_priced_size_and_defaults_to_1k() -> None:
    priced = {size for sizes in PRICES.values() for size in sizes}
    assert set(INPUTS["size"]["values"]) == priced == set(ALL_SIZES)
    assert INPUTS["size"]["default"] == "1K"


def test_the_prices_table_holds_the_dated_quotes() -> None:
    prices = tomllib.loads((PACKAGE / "prices.toml").read_text(encoding="utf-8"))
    assert prices["price_date"] == "2026-12-24"
    assert prices["currency"] == "USD"
    assert prices["unit"] == "image"
    table = {model: dict(prices["models"][model]) for model in prices["models"]}
    assert table == PRICES


def test_the_generate_capability_is_paid() -> None:
    assert CAPABILITY["paid"] is True


def test_the_backend_models_are_the_model_input_values_with_the_google_terms() -> None:
    models = MANIFEST["models"]
    assert {entry["id"] for entry in models} == set(INPUTS["model"]["values"])
    for entry in models:
        assert entry["backend"] is True
        assert entry["provider"] == "Google"
        assert entry["requires_acceptance"] is False
        assert entry["commercial_use"] is True
        assert entry["spdx"] == "LicenseRef-Google-Gemini-API-Terms"
        assert entry["terms_url"] == "https://ai.google.dev/gemini-api/terms"


def test_the_registry_indexes_the_package_as_experimental() -> None:
    index = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
    entries = {entry["name"]: entry for entry in index["packages"]}
    assert entries["byok-google"]["experimental"] is True
    assert "byok-openai" in entries


# The dry run: quotes per model and size, with no credentials and no network.


@pytest.mark.parametrize(
    ("model", "size", "amount"),
    [(model, size, price) for model, sizes in PRICES.items() for size, price in sizes.items()],
)
def test_dry_run_quotes_each_model_and_size(
    tmp_path: Path, model: str, size: str, amount: float
) -> None:
    out = RUNNER.dry_run(
        request_for(tmp_path, "dry-run", {"prompt": "A vice.", "model": model, "size": size})
    )
    cost = out["images"][0]["cost"]
    assert cost["model"] == model
    assert cost["size"] == size
    assert cost["amount"] == amount
    assert cost["basis"] == "estimate"
    assert cost["price_date"] == "2026-12-24"
    assert cost["currency"] == "USD"


@pytest.mark.parametrize(
    ("model", "size", "amount"),
    [(model, size, price) for model, sizes in PRICES.items() for size, price in sizes.items()],
)
def test_dry_run_quote_equals_the_recorded_estimate(
    tmp_path: Path, model: str, size: str, amount: float
) -> None:
    out = RUNNER.dry_run(
        request_for(tmp_path, "dry-run", {"prompt": "A vice.", "model": model, "size": size})
    )
    quote = out["quote"]
    assert quote["amount"] == amount == out["images"][0]["cost"]["amount"]
    assert quote["currency"] == "USD"
    assert "2026-12-24" in quote["basis"]
    assert "prices.toml" in quote["basis"]
    assert "no key or network" in quote["basis"]


def test_dry_run_defaults_to_nano_banana_3_at_1k(tmp_path: Path) -> None:
    out = RUNNER.dry_run(request_for(tmp_path, "dry-run", {"prompt": "A vice."}))
    rendered = out["images"][0]
    assert rendered["model"] == "gemini-nano-banana-3"
    assert rendered["size"] == "1K"
    assert rendered["cost"]["amount"] == PRICES["gemini-nano-banana-3"]["1K"]


def test_dry_run_names_the_missing_secret_and_says_it_is_billed_to_you(tmp_path: Path) -> None:
    out = RUNNER.dry_run(request_for(tmp_path, "dry-run", {"prompt": "A vice."}))
    warnings = " ".join(out["warnings"])
    assert SECRET_NAME in warnings
    assert "run facet auth login byok-google" in warnings
    assert "billed to your Google account" in warnings
    assert out["images"][0]["account"] == "(not set)"


def test_dry_run_never_reads_the_secret(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    RUNNER.dry_run(request_for(tmp_path, "dry-run", {"prompt": "A vice."}))
    assert CALLS == []


def test_dry_run_sends_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[Any] = []
    monkeypatch.setattr(RUNNER.urllib.request, "urlopen", lambda *a, **k: sent.append(a))
    RUNNER.dry_run(request_for(tmp_path, "dry-run", {"prompt": "A vice."}))
    assert sent == []


@pytest.mark.parametrize(
    ("inputs", "fragment"),
    [
        ({"prompt": "A vice.", "model": "gpt-image-1"}, "unknown model"),
        ({"prompt": "A vice.", "size": "16K"}, "unknown size"),
        (
            {"prompt": "A vice.", "model": "gemini-3.1-flash-image", "size": "8K"},
            "does not render 8K",
        ),
        (
            {"prompt": "A vice.", "model": "gemini-3.1-flash-lite-image", "size": "2K"},
            "does not render 2K",
        ),
        (
            {"prompt": "A vice.", "model": "gemini-nano-banana-2.1", "size": "8K"},
            "does not render 8K",
        ),
        ({"prompt": "   "}, "no prompt"),
    ],
)
def test_dry_run_refuses_what_the_model_or_size_lacks(
    tmp_path: Path, inputs: dict[str, Any], fragment: str
) -> None:
    with pytest.raises(ValueError, match=fragment):
        RUNNER.dry_run(request_for(tmp_path, "dry-run", inputs))


def test_the_error_constant_names_the_charge_and_the_no_retry_rule() -> None:
    assert MAY_BE_CHARGED in RUNNER.MAY_BE_CHARGED
    assert "does not retry" in RUNNER.MAY_BE_CHARGED


# The preview, the skill and the docs: the same notice, models, prices and watermark.


def _skill() -> str:
    return (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")


def _readme() -> str:
    return (PACKAGE / "README.md").read_text(encoding="utf-8")


def _docs() -> str:
    return " ".join((ROOT / "docs" / "byok-google.md").read_text(encoding="utf-8").split())


def test_the_skill_front_matter_names_the_package() -> None:
    first, second, _rest = _skill().split("---", 2)
    assert first == ""
    assert "name: byok-google" in second.splitlines()
    description = next(
        line.removeprefix("description:").strip()
        for line in second.splitlines()
        if line.startswith("description:")
    )
    assert DESCRIPTION_MIN <= len(description) <= DESCRIPTION_MAX


@pytest.mark.parametrize("text", [_skill, _readme, _docs])
def test_each_page_opens_with_the_experimental_notice_and_the_billing_line(text: Any) -> None:
    body = text()
    assert "Experimental" in body
    assert "billed to your own Google account" in body or "billed to your Google account" in body


@pytest.mark.parametrize("text", [_skill, _readme, _docs])
def test_each_page_lists_the_models_the_dated_prices_and_the_watermark(text: Any) -> None:
    body = text()
    for model in PRICES:
        assert model in body
    for price in ("0.0336", "0.3402", "0.151"):
        assert price in body
    assert "SynthID" in body


@pytest.mark.parametrize("text", [_skill, _readme])
def test_the_skill_and_readme_date_the_prices_as_prices_toml_does(text: Any) -> None:
    assert "2026-12-24" in text()


def test_the_skill_states_pricing_and_the_key_handoff_and_never_handles_a_secret() -> None:
    body = _skill()
    assert "## Pricing and data" in body
    assert "## Authentication" in body
    assert SECRET_NAME in body
    assert "facet auth login byok-google" in body
    assert "never handles a secret" in body


def test_the_docs_page_states_the_sign_in_steps_and_the_timeout_rule() -> None:
    body = _docs()
    assert "Create API key" in body
    assert "Monthly spend cap" in body
    assert MAY_BE_CHARGED in body
    assert "does not retry" in body


@pytest.mark.parametrize("text", [_skill, _readme, _docs])
def test_each_page_names_the_saved_raw_answer_for_a_paid_unreadable_answer(text: Any) -> None:
    body = " ".join(text().split())
    assert "raw-answer.json" in body
    assert "probably charged" in body


@pytest.mark.parametrize("text", [_skill, _readme, _docs])
def test_each_page_says_the_prompt_lives_in_the_record_and_how_to_mark_ai(text: Any) -> None:
    body = " ".join(text().split())
    assert "kept in the record next to the image" in body
    assert "not inside the file" in body
    assert "lists the model that made it" in body
    assert "counts the image as AI-generated" in body
    assert "AI-generated notice" not in body


@pytest.mark.parametrize("text", [_skill, _readme, _docs])
def test_each_page_describes_the_dry_run_quote_and_the_confirmation(text: Any) -> None:
    body = " ".join(text().split())
    assert "--dry-run" in body
    assert "--yes" in body
    assert "quote: " in body
    assert "exits 11" in body


@pytest.mark.parametrize("text", [_skill, _readme, _docs])
def test_each_page_offers_generation_only_and_never_editing(text: Any) -> None:
    body = text().lower()
    for phrase in ("editing", "image edit", "edit an image", "edit the image", "inpaint"):
        assert phrase not in body


def test_the_manifest_and_the_index_never_mention_editing() -> None:
    assert "edit" not in MANIFEST["description"].lower()
    assert "edit" not in MANIFEST["capabilities"]["generate"]["summary"].lower()
    index = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
    assert all(
        "edit" not in str(entry).lower()
        for entry in index["packages"]
        if entry["name"] == "byok-google"
    )
