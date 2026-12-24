"""The instagram staging bucket: SigV4 against the AWS vector, staging, cleanup and secrecy.

The fake S3 bucket on 127.0.0.1 receives every PUT, GET and DELETE. The
secrets come from a stand-in for facet's secret reader; no network is used
and nothing touches ~/.facet.
"""

from __future__ import annotations

import importlib.util
import os
import re
import signal
import subprocess
import sys
import types
import urllib.parse
import urllib.request
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pytest
from instagram_fakes import FakeS3, fake_s3

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "instagram"
ACCESS_KEY = "AKIAFAKEACCESSKEY0001"
SECRET_KEY = "fake/secret+key/for/the/tests0000001"
BUCKET = "facet-staging"
REGION = "auto"
NAMES_DRAWN = 50
FILES_STAGED = 2
MODULE_PATH = str(PACKAGE / "instagram_storage.py")
OBJECT_RE = re.compile(r"^facet/[0-9a-f]{32}\.(jpg|mp4|mov)$")
ENV_NAMES = {
    "storage-endpoint": "FACET_SECRET_STORAGE_ENDPOINT",
    "storage-bucket": "FACET_SECRET_STORAGE_BUCKET",
    "storage-region": "FACET_SECRET_STORAGE_REGION",
    "storage-access-key": "FACET_SECRET_STORAGE_ACCESS_KEY",
    "storage-secret-key": "FACET_SECRET_STORAGE_SECRET_KEY",
}


def _stub_sdk() -> ModuleType:
    """The SDK stand-in: each secret comes from its FACET_SECRET_* variable."""
    stub = types.ModuleType("facet_runner_sdk")

    def secret(name: str) -> str:
        try:
            return os.environ[ENV_NAMES[name]]
        except KeyError:
            raise KeyError(f"secret {name} is not set") from None

    stub.__dict__["secret"] = secret
    return stub


def _load_storage() -> ModuleType:
    """The package's storage module, loaded under its runner name."""
    spec = importlib.util.spec_from_file_location(
        "instagram_storage", PACKAGE / "instagram_storage.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sys.modules.setdefault("facet_runner_sdk", _stub_sdk())
STORAGE = _load_storage()


@pytest.fixture
def bucket(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeS3]:
    """A fake bucket, with the five storage secrets stored to point at it."""
    monkeypatch.setitem(sys.modules, "facet_runner_sdk", _stub_sdk())
    with fake_s3() as store:
        values = {
            "storage-endpoint": store.url,
            "storage-bucket": BUCKET,
            "storage-region": REGION,
            "storage-access-key": ACCESS_KEY,
            "storage-secret-key": SECRET_KEY,
        }
        for name, value in values.items():
            monkeypatch.setenv(ENV_NAMES[name], value)
        yield store


def _file(tmp_path: Path, name: str = "photo.jpg", body: bytes = b"jpeg-bytes") -> Path:
    path = tmp_path / name
    path.write_bytes(body)
    return path


def _signature(url: str) -> str:
    """The X-Amz-Signature of a presigned URL."""
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    return query["X-Amz-Signature"][0]


def _secrets_absent(*texts: str) -> None:
    """No credential or signature appears in any of the texts."""
    for text in texts:
        assert ACCESS_KEY not in text
        assert SECRET_KEY not in text


def test_the_signer_reproduces_the_published_aws_presigned_example() -> None:
    creds = STORAGE.Credentials(
        "AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "us-east-1"
    )
    moment = datetime(2013, 5, 24, 0, 0, 0, tzinfo=UTC)
    query = STORAGE.presign_query(
        creds, "examplebucket.s3.amazonaws.com", "/test.txt", moment, 86400
    )
    assert query.endswith(
        "&X-Amz-Signature=aeeed9bbccd4d02ee5c0109b86d86835f995330da4c265957d157751f604d404"
    )
    assert (
        "X-Amz-Credential=AKIAIOSFODNN7EXAMPLE%2F20130524%2Fus-east-1%2Fs3%2Faws4_request" in query
    )
    assert "X-Amz-Expires=86400" in query
    assert "X-Amz-SignedHeaders=host" in query


def test_an_https_endpoint_is_accepted_and_plain_http_is_refused_off_loopback() -> None:
    assert STORAGE.check_endpoint("https://account.r2.example.com").scheme == "https"
    assert STORAGE.check_endpoint("http://127.0.0.1:9000").netloc == "127.0.0.1:9000"
    with pytest.raises(ValueError, match="https://"):
        STORAGE.check_endpoint("http://storage.example.com")
    with pytest.raises(ValueError, match="https://"):
        STORAGE.check_endpoint("ftp://storage.example.com")
    with pytest.raises(ValueError, match="without a path"):
        STORAGE.check_endpoint("https://storage.example.com/bucket")


def test_the_settings_refuse_an_unstored_secret_with_its_fix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "facet_runner_sdk", _stub_sdk())
    for variable in ENV_NAMES.values():
        monkeypatch.delenv(variable, raising=False)
    with pytest.raises(ValueError) as caught:
        STORAGE.settings()
    assert str(caught.value) == (
        "storage-endpoint is not stored; run facet secret set instagram storage-endpoint"
    )


def test_an_upload_is_put_then_deleted_on_success(bucket: FakeS3, tmp_path: Path) -> None:
    path = _file(tmp_path)
    with STORAGE.staged([path]) as urls:
        assert len(urls) == 1
        (key,) = bucket.objects
        assert OBJECT_RE.match(key.removeprefix(f"/{BUCKET}/"))
        assert bucket.objects[key] == b"jpeg-bytes"
        fetched = urllib.request.urlopen(urls[0], timeout=10).read()
        assert fetched == b"jpeg-bytes"
    assert bucket.objects == {}
    methods = [request["method"] for request in bucket.requests]
    assert methods == ["PUT", "GET", "DELETE"]


def test_the_urls_come_back_in_the_order_of_the_paths(bucket: FakeS3, tmp_path: Path) -> None:
    first = _file(tmp_path, "a.jpg", b"one")
    second = _file(tmp_path, "b.mp4", b"two")
    with STORAGE.staged([first, second]) as urls:
        bodies = [urllib.request.urlopen(url, timeout=10).read() for url in urls]
        assert bodies == [b"one", b"two"]
        assert urls[1].split("?", 1)[0].endswith(".mp4")
    assert bucket.objects == {}


def test_the_objects_are_deleted_after_an_exception(bucket: FakeS3, tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="boom"), STORAGE.staged([_file(tmp_path)]):
        raise RuntimeError("boom")
    assert bucket.objects == {}
    assert [request["method"] for request in bucket.requests][-1] == "DELETE"


def test_the_objects_are_deleted_after_a_keyboard_interrupt(bucket: FakeS3, tmp_path: Path) -> None:
    with pytest.raises(KeyboardInterrupt), STORAGE.staged([_file(tmp_path)]):
        raise KeyboardInterrupt
    assert bucket.objects == {}


def test_the_objects_are_deleted_after_a_sigterm_while_staged(
    bucket: FakeS3, tmp_path: Path
) -> None:
    path = _file(tmp_path)
    script = (
        "import importlib.util, os, signal, sys, types\n"
        "from pathlib import Path\n"
        "stub = types.ModuleType('facet_runner_sdk')\n"
        "stub.secret = lambda name: os.environ['FACET_SECRET_' + name.upper().replace('-', '_')]\n"
        "sys.modules['facet_runner_sdk'] = stub\n"
        f"spec = importlib.util.spec_from_file_location('instagram_storage', {MODULE_PATH!r})\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        f"with module.staged([Path({str(path)!r})]):\n"
        "    os.kill(os.getpid(), signal.SIGTERM)\n"
        "    print('still running')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 128 + signal.SIGTERM
    assert "still running" not in result.stdout
    assert bucket.objects == {}
    assert [request["method"] for request in bucket.requests][-1] == "DELETE"


def test_the_signal_handlers_are_restored_after_staging(bucket: FakeS3, tmp_path: Path) -> None:
    before = (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGHUP))
    with STORAGE.staged([_file(tmp_path)]):
        assert signal.getsignal(signal.SIGTERM) is not before[0]
    assert (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGHUP)) == before


def test_a_failed_delete_is_a_warning_that_names_the_key_only(
    bucket: FakeS3, tmp_path: Path
) -> None:
    warnings: list[str] = []
    path = _file(tmp_path)
    with STORAGE.staged([path], warnings) as urls:
        (key,) = bucket.objects
        bucket.fail_delete.add(key)
    assert len(warnings) == 1
    warning = warnings[0]
    assert key.removeprefix(f"/{BUCKET}/") in warning
    assert "the object remains in the bucket" in warning
    assert "a bucket rule can expire the facet/ prefix" in warning
    assert _signature(urls[0]) not in warning
    assert "X-Amz-" not in warning


def test_a_failed_delete_does_not_hide_the_outcome_of_the_body(
    bucket: FakeS3, tmp_path: Path
) -> None:
    warnings: list[str] = []
    with pytest.raises(KeyError, match="original"), STORAGE.staged([_file(tmp_path)], warnings):
        bucket.fail_delete.update(bucket.objects)
        raise KeyError("original")
    assert len(warnings) == 1


def test_a_refused_delete_names_the_status_and_code_only(bucket: FakeS3) -> None:
    storage = STORAGE.Storage(STORAGE.settings())
    bucket.fail_delete.add(f"/{BUCKET}/facet/{'a' * 32}.jpg")
    with pytest.raises(RuntimeError) as caught:
        storage.delete_object(f"facet/{'a' * 32}.jpg")
    assert str(caught.value) == "object storage refused the request: HTTP 500 InternalError"


def test_a_presigned_url_lasts_one_hour(bucket: FakeS3, tmp_path: Path) -> None:
    with STORAGE.staged([_file(tmp_path)]) as urls:
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(urls[0]).query)
        assert query["X-Amz-Expires"] == ["3600"]
        assert query["X-Amz-SignedHeaders"] == ["host"]


def test_a_presigned_url_for_a_bad_lifetime_is_refused(bucket: FakeS3) -> None:
    storage = STORAGE.Storage(STORAGE.settings())
    with pytest.raises(ValueError, match="lasts 1 to"):
        storage.presign_get("facet/" + "b" * 32 + ".jpg", expires=0)


def test_the_object_names_are_random_distinct_and_under_the_prefix() -> None:
    names = [STORAGE.new_key(".jpg") for _ in range(NAMES_DRAWN)]
    assert len(set(names)) == NAMES_DRAWN
    for name in names:
        assert OBJECT_RE.match(name)
        assert name.startswith("facet/")


def test_the_object_name_never_derives_from_the_file_name() -> None:
    assert "holiday" not in STORAGE.new_key(".jpg")
    assert STORAGE.new_key(".MOV").endswith(".mov")


def test_a_jpeg_input_is_named_with_the_jpg_extension() -> None:
    assert STORAGE.new_key(".jpeg").endswith(".jpg")


def test_a_signal_during_cleanup_does_not_skip_the_remaining_deletes(
    bucket: FakeS3, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_delete = STORAGE.Storage.delete_object
    calls: list[str] = []

    def interrupted_once(self: object, key: str) -> None:
        calls.append(key)
        real_delete(self, key)
        if len(calls) == 1:
            raise KeyboardInterrupt

    monkeypatch.setattr(STORAGE.Storage, "delete_object", interrupted_once)
    paths = [_file(tmp_path, "a.jpg", b"one"), _file(tmp_path, "b.jpg", b"two")]
    with pytest.raises(KeyboardInterrupt), STORAGE.staged(paths):
        pass
    assert len(calls) == FILES_STAGED
    assert bucket.objects == {}


def test_the_object_name_refuses_an_unknown_extension() -> None:
    with pytest.raises(ValueError, match="cannot be staged"):
        STORAGE.new_key(".png")


@pytest.mark.parametrize(
    ("suffix", "content_type"),
    [
        (".jpg", "image/jpeg"),
        (".jpeg", "image/jpeg"),
        (".mp4", "video/mp4"),
        (".mov", "video/quicktime"),
    ],
)
def test_each_extension_maps_to_its_content_type(suffix: str, content_type: str) -> None:
    assert STORAGE.content_type_for(suffix) == content_type


@pytest.mark.parametrize("suffix", [".png", ".webp", ".gif", ""])
def test_any_other_extension_is_refused(suffix: str) -> None:
    with pytest.raises(ValueError):
        STORAGE.content_type_for(suffix)


def test_the_put_sends_the_content_type_and_no_acl_header(bucket: FakeS3, tmp_path: Path) -> None:
    with STORAGE.staged([_file(tmp_path, "clip.mov", b"movie")]):
        (put,) = [request for request in bucket.requests if request["method"] == "PUT"]
    headers = {name.lower(): value for name, value in put["headers"].items()}
    assert headers["content-type"] == "video/quicktime"
    assert not any(name.startswith(("x-amz-acl", "x-amz-grant")) for name in headers)
    assert "acl" not in headers
    assert headers["authorization"].startswith("AWS4-HMAC-SHA256 Credential=")
    assert (
        "SignedHeaders=content-type;host;x-amz-content-sha256;x-amz-date"
        in headers["authorization"]
    )


def test_the_delete_signs_an_empty_payload(bucket: FakeS3, tmp_path: Path) -> None:
    with STORAGE.staged([_file(tmp_path)]):
        pass
    (delete,) = [request for request in bucket.requests if request["method"] == "DELETE"]
    headers = {name.lower(): value for name, value in delete["headers"].items()}
    assert headers["x-amz-content-sha256"] == STORAGE.EMPTY_SHA256


def test_no_secret_or_signature_appears_in_a_full_run(
    bucket: FakeS3,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    written = _file(tmp_path)
    warnings: list[str] = []
    with caplog.at_level("DEBUG"):
        with STORAGE.staged([written], warnings) as urls:
            signature = _signature(urls[0])
            bucket.fail_delete.update(bucket.objects)
        streams = capsys.readouterr()
    output = streams.out + streams.err + caplog.text
    for path in tmp_path.rglob("*"):
        if path.is_file():
            output += path.read_text(errors="ignore")
    output += "".join(warnings)
    assert warnings
    _secrets_absent(output)
    assert ACCESS_KEY not in output
    assert signature not in output
    assert "X-Amz-Signature" not in output
