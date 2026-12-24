"""The instagram package's private staging bucket: upload, delete and presigned reads.

Meta fetches the media it publishes from a URL, so each file is staged in the
person's own S3-compatible bucket (Cloudflare R2 is the documented example)
and Meta gets a presigned GET URL valid for one hour. The objects are named
``facet/<32 random hex>.<ext>`` and carry no ACL: the bucket stays private
and the URL is the only exposure, a bearer capability for its hour.

Stdlib only: AWS Signature Version 4 with path-style addressing, one
``http.client`` connection per call. ``staged`` removes every object it
uploaded on exit, in every case, and never prints, logs or returns a key's
credentials, a presigned URL or a signature.

Requires: stdlib
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import secrets
import signal
import threading
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO, NamedTuple

from facet_runner_sdk import secret

#: How long one storage call may take; a staged file is at most 300 MB.
TIMEOUT_S = 300.0
#: The first HTTP status that is a refusal rather than a success.
HTTP_ERROR_FLOOR = 300
#: The one hour a presigned GET stays valid, unless the caller asks otherwise.
PRESIGN_EXPIRES_S = 3600
#: The longest a presigned URL may last under Signature Version 4 (seven days).
MAX_PRESIGN_EXPIRES_S = 604800
#: The only host an ``http://`` endpoint may name: a loopback address never leaves the machine.
LOOPBACK = "127.0.0.1"
#: The prefix every staged object name carries.
PREFIX = "facet/"
#: The Content-Type each staged extension is uploaded with.
CONTENT_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
}
#: The payload hash a presigned URL signs: the body is not part of the URL.
UNSIGNED_PAYLOAD = "UNSIGNED-PAYLOAD"
#: The payload hash of an empty body, sent with a DELETE.
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
#: The algorithm name Signature Version 4 puts in every signature.
ALGORITHM = "AWS4-HMAC-SHA256"
#: The service name in the credential scope.
SERVICE = "s3"
#: The timestamp format of ``X-Amz-Date``.
AMZ_FORMAT = "%Y%m%dT%H%M%SZ"
#: The fixed name of the secrets the storage reads, in the order the settings hold them.
SECRET_NAMES = (
    "storage-endpoint",
    "storage-bucket",
    "storage-region",
    "storage-access-key",
    "storage-secret-key",
)
#: The message the warning carries when one staged object cannot be deleted.
REMAINS_WARNING = (
    "could not delete {key}: the object remains in the bucket; a bucket rule can "
    "expire the facet/ prefix"
)


class Settings(NamedTuple):
    """The five storage secrets, validated where they are read."""

    endpoint: str
    bucket: str
    region: str
    access_key: str
    secret_key: str


class Credentials(NamedTuple):
    """What Signature Version 4 signs with."""

    access_key: str
    secret_key: str
    region: str


class Endpoint(NamedTuple):
    """The scheme and the host (with any port) of the storage API."""

    scheme: str
    netloc: str


def check_endpoint(endpoint: str) -> Endpoint:
    """The endpoint split into scheme and host; ``http://`` is allowed for 127.0.0.1 only."""
    parts = urllib.parse.urlsplit(endpoint)
    if parts.scheme == "https" and parts.hostname:
        valid = True
    else:
        valid = parts.scheme == "http" and parts.hostname == LOOPBACK
    if not valid:
        raise ValueError("the storage endpoint must be an https:// address")
    if parts.path not in ("", "/") or parts.query or parts.fragment or parts.username:
        raise ValueError("the storage endpoint is the bare address of the API, without a path")
    return Endpoint(scheme=parts.scheme, netloc=parts.netloc)


def _read_secret(name: str) -> str:
    """One storage secret, or a ValueError that names the command that stores it."""
    try:
        value = secret(name)
    except KeyError:
        raise ValueError(f"{name} is not stored; run facet secret set instagram {name}") from None
    if not value:
        raise ValueError(f"{name} is empty; run facet secret set instagram {name}")
    return value


def settings() -> Settings:
    """The five storage secrets, with the endpoint checked for its scheme."""
    values = [_read_secret(name) for name in SECRET_NAMES]
    check_endpoint(values[0])
    return Settings(*values)


def content_type_for(suffix: str) -> str:
    """The Content-Type a staged extension is uploaded with; other extensions are refused."""
    try:
        return CONTENT_TYPES[suffix.lower()]
    except KeyError:
        raise ValueError(f"{suffix or 'a file without an extension'} cannot be staged") from None


def new_key(suffix: str) -> str:
    """A fresh object name under ``facet/``: 32 random hex characters and the extension."""
    content_type_for(suffix)
    extension = ".jpg" if suffix.lower() == ".jpeg" else suffix.lower()
    return f"{PREFIX}{secrets.token_hex(16)}{extension}"


def _amz_time(now: datetime) -> tuple[str, str]:
    """The ``X-Amz-Date`` and the date stamp of a moment, in UTC."""
    moment = now.astimezone(UTC) if now.tzinfo else now.replace(tzinfo=UTC)
    return moment.strftime(AMZ_FORMAT), moment.strftime("%Y%m%d")


def _uri_encode(value: str) -> str:
    """RFC 3986 percent-encoding, as Signature Version 4 requires."""
    return urllib.parse.quote(value, safe="-_.~")


def canonical_path(path: str) -> str:
    """The request path with every segment percent-encoded and the slashes kept."""
    return "/".join(_uri_encode(part) for part in path.split("/"))


def _canonical_query(params: dict[str, str]) -> str:
    """The query string sorted by key with both sides encoded."""
    return "&".join(f"{_uri_encode(k)}={_uri_encode(v)}" for k, v in sorted(params.items()))


def _signing_key(secret_key: str, date_stamp: str, region: str) -> bytes:
    """The derived Signature Version 4 key for one day, region and service."""
    key = ("AWS4" + secret_key).encode("utf-8")
    for part in (date_stamp, region, SERVICE, "aws4_request"):
        key = hmac.new(key, part.encode("utf-8"), hashlib.sha256).digest()
    return key


def _signature(creds: Credentials, amz_date: str, date_stamp: str, canonical: str) -> str:
    """The hex signature of a canonical request under the credentials' scope."""
    scope = f"{date_stamp}/{creds.region}/{SERVICE}/aws4_request"
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    to_sign = "\n".join([ALGORITHM, amz_date, scope, digest])
    key = _signing_key(creds.secret_key, date_stamp, creds.region)
    return hmac.new(key, to_sign.encode("utf-8"), hashlib.sha256).hexdigest()


def presign_query(
    creds: Credentials, host: str, path: str, now: datetime, expires: int = PRESIGN_EXPIRES_S
) -> str:
    """The query string of a presigned GET for ``path`` on ``host``, signature included."""
    amz_date, date_stamp = _amz_time(now)
    scope = f"{date_stamp}/{creds.region}/{SERVICE}/aws4_request"
    params = {
        "X-Amz-Algorithm": ALGORITHM,
        "X-Amz-Credential": f"{creds.access_key}/{scope}",
        "X-Amz-Date": amz_date,
        "X-Amz-Expires": str(expires),
        "X-Amz-SignedHeaders": "host",
    }
    query = _canonical_query(params)
    canonical = f"GET\n{canonical_path(path)}\n{query}\nhost:{host}\n\nhost\n{UNSIGNED_PAYLOAD}"
    signature = _signature(creds, amz_date, date_stamp, canonical)
    return f"{query}&X-Amz-Signature={signature}"


def sign_headers(
    creds: Credentials,
    method: str,
    host: str,
    path: str,
    now: datetime,
    payload_hash: str,
    headers: dict[str, str],
) -> dict[str, str]:
    """The headers of a signed request: the given ones, the host and dates, and Authorization."""
    amz_date, date_stamp = _amz_time(now)
    signed = {
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    signed.update({name.lower(): value for name, value in headers.items()})
    names = sorted(signed)
    canonical_headers = "".join(f"{name}:{signed[name]}\n" for name in names)
    signed_names = ";".join(names)
    canonical = (
        f"{method}\n{canonical_path(path)}\n\n{canonical_headers}\n{signed_names}\n{payload_hash}"
    )
    signature = _signature(creds, amz_date, date_stamp, canonical)
    scope = f"{date_stamp}/{creds.region}/{SERVICE}/aws4_request"
    authorization = (
        f"{ALGORITHM} Credential={creds.access_key}/{scope}, "
        f"SignedHeaders={signed_names}, Signature={signature}"
    )
    return {**signed, "authorization": authorization}


def _s3_code(body: bytes) -> str:
    """The S3 error code of an XML error body, or an empty text when there is none."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return ""
    node = root.find("Code")
    return node.text or "" if node is not None else ""


def _refusal(status: int, body: bytes) -> str:
    """A refused call's text: the HTTP status and the S3 error code only."""
    code = _s3_code(body)
    detail = f"HTTP {status} {code}" if code else f"HTTP {status}"
    return f"object storage refused the request: {detail}"


def _digest(path: Path) -> tuple[str, int]:
    """The SHA-256 hex digest and the size of a file, read in blocks."""
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


class Storage:
    """The staging bucket: uploads, deletes and presigned reads over one endpoint."""

    def __init__(self, config: Settings) -> None:
        self._bucket = config.bucket
        self._endpoint = check_endpoint(config.endpoint)
        self._creds = Credentials(config.access_key, config.secret_key, config.region)

    def _path(self, key: str) -> str:
        """The path-style request path of an object: ``/<bucket>/<key>``."""
        if not key.startswith(PREFIX):
            raise ValueError("a staged object name starts with facet/")
        return f"/{self._bucket}/{key}"

    def _connection(self) -> http.client.HTTPConnection:
        """An unopened connection to the endpoint, over TLS unless it is loopback http."""
        if self._endpoint.scheme == "https":
            return http.client.HTTPSConnection(self._endpoint.netloc, timeout=TIMEOUT_S)
        return http.client.HTTPConnection(self._endpoint.netloc, timeout=TIMEOUT_S)

    def _call(self, method: str, key: str, headers: dict[str, str], body: BinaryIO | None) -> None:
        """Send one signed request; a status of 300 or more raises with the code only."""
        conn = self._connection()
        try:
            conn.request(method, self._path(key), body=body, headers=headers)
            response = conn.getresponse()
            status, payload = response.status, response.read()
        except TimeoutError:
            raise RuntimeError("object storage request failed: timeout") from None
        except (OSError, http.client.HTTPException):
            raise RuntimeError("object storage request failed: connection") from None
        finally:
            conn.close()
        if status >= HTTP_ERROR_FLOOR:
            raise RuntimeError(_refusal(status, payload))

    def put_object(self, key: str, path: Path) -> None:
        """Upload one prepared file under ``key`` with its extension's Content-Type, no ACL."""
        content_type = content_type_for(path.suffix)
        digest, size = _digest(path)
        headers = sign_headers(
            self._creds,
            "PUT",
            self._endpoint.netloc,
            self._path(key),
            datetime.now(UTC),
            digest,
            {"content-type": content_type},
        )
        headers["content-length"] = str(size)
        with path.open("rb") as body:
            self._call("PUT", key, headers, body)

    def delete_object(self, key: str) -> None:
        """Delete one object; the bucket answers success for an object already gone."""
        headers = sign_headers(
            self._creds,
            "DELETE",
            self._endpoint.netloc,
            self._path(key),
            datetime.now(UTC),
            EMPTY_SHA256,
            {},
        )
        self._call("DELETE", key, headers, None)

    def presign_get(self, key: str, expires: int = PRESIGN_EXPIRES_S) -> str:
        """A presigned GET URL for ``key`` that lasts ``expires`` seconds."""
        if not 1 <= expires <= MAX_PRESIGN_EXPIRES_S:
            raise ValueError(f"a presigned URL lasts 1 to {MAX_PRESIGN_EXPIRES_S} seconds")
        path = self._path(key)
        query = presign_query(self._creds, self._endpoint.netloc, path, datetime.now(UTC), expires)
        return f"{self._endpoint.scheme}://{self._endpoint.netloc}{canonical_path(path)}?{query}"


@contextmanager
def _termination_signals() -> Iterator[None]:
    """SIGTERM and SIGHUP raise SystemExit so cleanup runs; the old handlers return on exit."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def _exit(signum: int, _frame: object) -> None:
        raise SystemExit(128 + signum)

    previous = {signum: signal.signal(signum, _exit) for signum in (signal.SIGTERM, signal.SIGHUP)}
    try:
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def _upload_all(storage: Storage, paths: list[Path], keys: list[str]) -> list[str]:
    """Upload each file, recording its key before the call so a failure still cleans up."""
    urls: list[str] = []
    for path in paths:
        key = new_key(path.suffix)
        keys.append(key)
        storage.put_object(key, path)
        urls.append(storage.presign_get(key, PRESIGN_EXPIRES_S))
    return urls


def _remove_all(storage: Storage, keys: list[str], warnings: list[str]) -> None:
    """Delete every uploaded object; a failed delete becomes a key-only warning.

    A signal that arrives during cleanup does not skip the remaining deletes: it
    is held and re-raised once every key has been tried.
    """
    held: BaseException | None = None
    for key in keys:
        try:
            storage.delete_object(key)
        except (RuntimeError, ValueError, OSError):
            warnings.append(REMAINS_WARNING.format(key=key))
        except BaseException as signalled:
            if held is None:
                held = signalled
    if held is not None:
        raise held


@contextmanager
def staged(paths: list[Path], warnings: list[str] | None = None) -> Iterator[list[str]]:
    """Upload ``paths`` (already prepared) and yield their presigned URLs in order.

    Every object uploaded is deleted on exit, on success, an exception, a
    KeyboardInterrupt or SIGTERM/SIGHUP. A failed delete is appended to
    ``warnings`` (the caller's list when given) and never hides the outcome.
    """
    sink: list[str] = [] if warnings is None else warnings
    storage = Storage(settings())
    keys: list[str] = []
    with _termination_signals():
        try:
            yield _upload_all(storage, paths, keys)
        finally:
            _remove_all(storage, keys, sink)
