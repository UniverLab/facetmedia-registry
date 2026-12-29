"""The resumable upload of a video from disk to Instagram (Unified Login).

A reel, a video story or a carousel's video is not staged in the bucket for an
account connected with Unified Login: facet creates the container with
``upload_type=resumable``, which answers the upload address, then POSTs the
file there with the ``Authorization: OAuth`` token, the ``offset`` already
confirmed and the ``file_size``.

An interrupted send resumes: the container's ``video_status`` says how many
bytes Instagram confirmed, and the rest is sent from that offset, up to
``RESUME_LIMIT`` resumes. A container Instagram no longer knows starts the
upload again from byte zero. Progress goes to stderr; the token never does.

Requires: stdlib
"""

from __future__ import annotations

import http.client
import sys
import urllib.parse
from collections.abc import Mapping
from pathlib import Path
from typing import IO

import instagram_client

#: How many times a failed send resumes before the upload is given up.
RESUME_LIMIT = 3
#: The bytes read from the file per progress step.
CHUNK_BYTES = 1024 * 1024
#: How long one send may take; the upload host answers once the file is in.
SEND_TIMEOUT_S = 300.0
#: The first and the first non-success HTTP status of a successful upload answer.
HTTP_OK = 200
HTTP_MULTIPLE = 300
#: The upload address's header that names the bytes already confirmed.
OFFSET_HEADER = "offset"
#: The upload address's header that names the whole file's size.
FILE_SIZE_HEADER = "file_size"


class _Progress:
    """The file from ``offset`` to its end, read in chunks, with progress on stderr."""

    def __init__(self, handle: IO[bytes], name: str, offset: int, size: int) -> None:
        self._handle = handle
        self._name = name
        self._sent = offset
        self._reported = offset
        self._size = size

    def read(self, amount: int = CHUNK_BYTES) -> bytes:
        chunk = self._handle.read(amount)
        self._sent += len(chunk)
        if self._sent - self._reported >= CHUNK_BYTES or self._sent == self._size:
            self._reported = self._sent
            sys.stderr.write(f"uploading {self._name}: {self._sent} of {self._size} bytes\n")
        return chunk


def create(token: str, user_id: str, query: Mapping[str, str], base: str) -> tuple[str, str]:
    """Create the resumable container; answer its id and the address the file goes to."""
    answer = instagram_client._request(
        "POST",
        f"/{user_id}/media",
        token,
        query={**query, "upload_type": "resumable"},
        base=base,
    )
    container = answer.get("id")
    address = answer.get("uri")
    if not isinstance(container, str) or not container:
        raise ValueError("Instagram answered no container id for the video")
    if not isinstance(address, str) or not address:
        raise ValueError("Instagram answered no upload address for the video")
    return container, address


def confirmed(token: str, container: str, base: str) -> int | None:
    """The bytes Instagram confirmed for the container, or None when the container is gone."""
    try:
        answer = instagram_client._request(
            "GET",
            f"/{container}",
            token,
            query={"fields": "video_status"},
            base=base,
        )
    except (RuntimeError, ValueError):
        return None
    status = answer.get("video_status")
    phase = status.get("uploading_phase") if isinstance(status, dict) else None
    sent = phase.get("bytes_transferred") if isinstance(phase, dict) else None
    if isinstance(sent, bool) or not isinstance(sent, int):
        return 0
    return sent


def _connection(address: str) -> http.client.HTTPConnection:
    """A connection to the upload address's host, over TLS when the address says https."""
    parts = urllib.parse.urlsplit(address)
    if parts.scheme == "https":
        return http.client.HTTPSConnection(parts.netloc, timeout=SEND_TIMEOUT_S)
    return http.client.HTTPConnection(parts.netloc, timeout=SEND_TIMEOUT_S)


def _target(address: str) -> str:
    """The path and query of the upload address, the part a request line carries."""
    parts = urllib.parse.urlsplit(address)
    target = parts.path or "/"
    return f"{target}?{parts.query}" if parts.query else target


def send(token: str, address: str, path: Path, offset: int) -> None:
    """POST the file from ``offset`` to the end to the upload address.

    A refusal raises RuntimeError with the status only; the token is never in the text.
    """
    size = path.stat().st_size
    headers = {
        "Authorization": f"OAuth {token}",
        OFFSET_HEADER: str(offset),
        FILE_SIZE_HEADER: str(size),
        "Content-Length": str(size - offset),
    }
    connection = _connection(address)
    try:
        with path.open("rb") as handle:
            handle.seek(offset)
            body = _Progress(handle, path.name, offset, size)
            connection.request("POST", _target(address), body=body, headers=headers)
            response = connection.getresponse()
            response.read()
    finally:
        connection.close()
    if not HTTP_OK <= response.status < HTTP_MULTIPLE:
        raise RuntimeError(f"Instagram refused the video upload with HTTP {response.status}")


def upload(token: str, user_id: str, query: Mapping[str, str], path: Path, base: str) -> str:
    """Upload the video and answer its container id, resuming any interrupted send.

    Each failed send is one resume; after ``RESUME_LIMIT`` resumes the upload
    fails and the message names how many bytes Instagram confirmed.
    """
    container, address = create(token, user_id, query, base)
    offset = 0
    resumes = 0
    while True:
        try:
            send(token, address, path, offset)
            return container
        except (RuntimeError, OSError):
            resumes += 1
            sent = confirmed(token, container, base)
            if resumes > RESUME_LIMIT:
                raise ValueError(
                    f"the video upload failed after {RESUME_LIMIT} resumes; "
                    f"Instagram confirmed {sent or 0} bytes of {path.name}"
                ) from None
            if sent is None:
                container, address = create(token, user_id, query, base)
                offset = 0
            else:
                offset = max(0, min(sent, path.stat().st_size))
