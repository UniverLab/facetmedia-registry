"""The comfy-class gate fails when a mapped model or class has no place in the pin.

``scripts/check-comfy-classes.py`` runs against temporary package trees whose
``supported_models.py`` comes from a fake fetch. Nothing reaches the network.
"""

from __future__ import annotations

import importlib.util
import io
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check-comfy-classes.py"
REV = "96489a738aa2b10cf8505d63348543d5d9e0595a"
PACKAGE = "demo"
MODEL_PATH = "wan2v2-unet/Wan2_2-TI2V-5B.safetensors"
MODEL_ID = "wan2v2-unet"
CLASS = "WAN22_T2V"
RETRY_ATTEMPTS = 4
SINGLE_ATTEMPT = 1
RETRIED_ONCE = 2
NOT_FOUND = 404
UNAVAILABLE = 503

SUPPORTED = (
    "class Flux2(Flux):\n    pass\n\n"
    "class WAN21_T2V(supported_models_base.BASE):\n    pass\n\n"
    "class WAN22_T2V(WAN21_T2V):\n    pass\n"
)


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_comfy_classes", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CHECK = _load_script()
Fetch = Callable[[str], str]


def _fake_fetch(source: str = SUPPORTED) -> Fetch:
    requested: list[str] = []

    def fetch(rev: str) -> str:
        requested.append(rev)
        return source

    fetch.requested = requested  # type: ignore[attr-defined]
    return fetch


def _write_package(
    root: Path,
    *,
    class_map: str | None = f'[models]\n{MODEL_ID} = "{CLASS}"\n',
    unet_name: str = "Wan2_2-TI2V-5B.safetensors",
    server: bool = True,
) -> Path:
    package = root / "packages" / PACKAGE
    (package / "flows").mkdir(parents=True)
    manifest = f'name = "{PACKAGE}"\nversion = "0.1.0"\n\n'
    if server:
        manifest += f'[engine.server]\nrev = "{REV}"\n\n'
    manifest += f'[[models]]\nid = "{MODEL_ID}"\npath = "{MODEL_PATH}"\n'
    (package / "package.toml").write_text(manifest, encoding="utf-8")
    graph = {"unet": {"class_type": "UNETLoader", "inputs": {"unet_name": unet_name}}}
    (package / "flows" / "demo.json").write_text(json.dumps({"graph": graph}), encoding="utf-8")
    if class_map is not None:
        (package / CHECK.CLASSES_FILE).write_text(class_map, encoding="utf-8")
    return package


def test_a_mapped_model_with_a_present_class_passes(tmp_path: Path) -> None:
    package = _write_package(tmp_path)
    fetch = _fake_fetch()
    assert CHECK.check_package(package, fetch) == []
    assert fetch.requested == [REV]  # type: ignore[attr-defined]


def test_a_model_missing_from_the_map_fails_with_package_model_and_rev(tmp_path: Path) -> None:
    package = _write_package(tmp_path, class_map='[models]\nother-unet = "Flux2"\n')
    failures = CHECK.check_package(package, _fake_fetch())
    assert len(failures) == 1
    assert PACKAGE in failures[0]
    assert MODEL_ID in failures[0]
    assert REV in failures[0]


def test_a_class_missing_from_the_fixture_fails_with_package_model_class_and_rev(
    tmp_path: Path,
) -> None:
    package = _write_package(tmp_path)
    failures = CHECK.check_package(package, _fake_fetch("class WAN21_T2V(BASE):\n    pass\n"))
    assert len(failures) == 1
    for part in (PACKAGE, MODEL_ID, CLASS, REV):
        assert part in failures[0]


def test_a_class_name_that_only_prefixes_a_longer_name_is_missing(tmp_path: Path) -> None:
    package = _write_package(tmp_path)
    failures = CHECK.check_package(package, _fake_fetch("class WAN22_T2V_Plus(WAN21_T2V):\n"))
    assert len(failures) == 1
    assert CLASS in failures[0]


def test_a_package_without_its_classes_file_fails_by_name(tmp_path: Path) -> None:
    package = _write_package(tmp_path, class_map=None)
    failures = CHECK.check_package(package, _fake_fetch())
    assert len(failures) == 1
    assert PACKAGE in failures[0]
    assert CHECK.CLASSES_FILE in failures[0]


def test_an_unet_file_matching_no_manifest_path_fails(tmp_path: Path) -> None:
    package = _write_package(tmp_path, unet_name="unknown.safetensors")
    failures = CHECK.check_package(package, _fake_fetch())
    assert len(failures) == 1
    assert "unknown.safetensors" in failures[0]


def test_a_flow_that_is_not_json_fails_rather_than_hiding_its_models(tmp_path: Path) -> None:
    package = _write_package(tmp_path)
    (package / "flows" / "broken.json").write_text("{not json", encoding="utf-8")
    failures = CHECK.check_package(package, _fake_fetch())
    assert len(failures) == 1
    assert PACKAGE in failures[0]
    assert "broken.json" in failures[0]


def test_a_classes_file_that_is_not_toml_fails(tmp_path: Path) -> None:
    package = _write_package(tmp_path, class_map="[models\n")
    failures = CHECK.check_package(package, _fake_fetch())
    assert len(failures) == 1
    assert PACKAGE in failures[0]
    assert CHECK.CLASSES_FILE in failures[0]


def test_a_fetch_error_is_reported_not_raised(tmp_path: Path) -> None:
    package = _write_package(tmp_path)

    def unreachable(rev: str) -> str:
        raise urllib.error.URLError("offline")

    failures = CHECK.check_package(package, unreachable)
    assert len(failures) == 1
    assert REV in failures[0]
    assert "offline" in failures[0]


def test_a_package_without_a_server_or_unet_flows_is_not_checked(tmp_path: Path) -> None:
    no_server = _write_package(tmp_path, server=False, class_map=None)
    assert CHECK.check_package(no_server, _fake_fetch()) == []
    no_unet = _write_package(tmp_path / "other", class_map=None)
    (no_unet / "flows" / "demo.json").write_text(json.dumps({"graph": {}}), encoding="utf-8")
    assert CHECK.check_package(no_unet, _fake_fetch()) == []


def test_main_exits_zero_when_every_package_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_package(tmp_path)
    assert CHECK.main(["--root", str(tmp_path)], fetch=_fake_fetch()) == 0
    assert capsys.readouterr().err == ""


def test_main_exits_one_and_prints_each_failure_on_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_package(tmp_path, class_map=None)
    assert CHECK.main(["--root", str(tmp_path)], fetch=_fake_fetch()) == 1
    err = capsys.readouterr().err
    assert PACKAGE in err
    assert CHECK.CLASSES_FILE in err


@pytest.fixture
def no_delays(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(CHECK, "RETRY_DELAYS", (0, 0, 0))


def _scripted_urlopen(monkeypatch: pytest.MonkeyPatch, outcomes: list[Any]) -> list[Any]:
    """Patch urlopen so call n raises outcomes[n] if it is an exception, else returns it as text."""
    calls: list[Any] = []

    def fake(request: Any, timeout: float | None = None) -> io.BytesIO:
        calls.append(request)
        outcome = outcomes[len(calls) - 1]
        if isinstance(outcome, BaseException):
            raise outcome
        return io.BytesIO(str(outcome).encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    return calls


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://example.invalid", code, "msg", None, io.BytesIO(b""))


def test_a_503_then_success_returns_the_text_after_one_retry(
    monkeypatch: pytest.MonkeyPatch, no_delays: None
) -> None:
    calls = _scripted_urlopen(monkeypatch, [_http_error(UNAVAILABLE), SUPPORTED])
    assert CHECK.fetch_supported(REV) == SUPPORTED
    assert len(calls) == RETRIED_ONCE


def test_four_consecutive_503s_raise_with_the_attempt_count(
    monkeypatch: pytest.MonkeyPatch, no_delays: None
) -> None:
    calls = _scripted_urlopen(monkeypatch, [_http_error(UNAVAILABLE)] * RETRY_ATTEMPTS)
    with pytest.raises(OSError) as info:
        CHECK.fetch_supported(REV)
    assert str(info.value).endswith(f"(after {RETRY_ATTEMPTS} attempts)")
    assert str(UNAVAILABLE) in str(info.value)
    assert len(calls) == RETRY_ATTEMPTS


def test_a_404_fails_after_exactly_one_attempt(
    monkeypatch: pytest.MonkeyPatch, no_delays: None
) -> None:
    calls = _scripted_urlopen(monkeypatch, [_http_error(NOT_FOUND)])
    with pytest.raises(urllib.error.HTTPError) as info:
        CHECK.fetch_supported(REV)
    assert info.value.code == NOT_FOUND
    assert "after" not in str(info.value)
    assert len(calls) == SINGLE_ATTEMPT


def test_a_refused_connection_is_retried(monkeypatch: pytest.MonkeyPatch, no_delays: None) -> None:
    calls = _scripted_urlopen(monkeypatch, [urllib.error.URLError("refused"), SUPPORTED])
    assert CHECK.fetch_supported(REV) == SUPPORTED
    assert len(calls) == RETRIED_ONCE


def test_a_class_missing_from_the_pin_still_exits_nonzero_through_the_real_fetch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    no_delays: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _write_package(tmp_path)
    _scripted_urlopen(monkeypatch, ["class Flux2(Flux):\n    pass\n"])
    assert CHECK.main(["--root", str(tmp_path)]) == 1
    assert CLASS in capsys.readouterr().err
