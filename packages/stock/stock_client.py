"""The stock package's thin client over the Pexels and Pixabay search APIs.

Stdlib only (``urllib``, ``json``): search the photo/video catalogues and
fetch chosen files. No SDK: every call below names the endpoint it hits,
sends the key the way that provider expects it, and returns decoded
payloads, so a failure reads as the HTTP status and the provider that
answered.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

#: How long one provider call may take; both catalogues answer in milliseconds.
TIMEOUT_S = 30.0
#: Hits requested per provider call; both APIs page, and one page per provider
#: is enough for an agent picking B-roll.
PER_PAGE = 20

PEXELS_PHOTOS_URL = "https://api.pexels.com/v1/search"
PEXELS_VIDEOS_URL = "https://api.pexels.com/videos/search"
PIXABAY_IMAGES_URL = "https://pixabay.com/api/"
PIXABAY_VIDEOS_URL = "https://pixabay.com/api/videos/"

#: File hosts whose bytes a provider's licence covers. A file URL on any
#: other host is an unknown licence and fails closed when commercial use is
#: required, so the record never stamps a provider licence on foreign bytes.
LICENSED_HOSTS = {
    "pexels": frozenset(
        {
            "images.pexels.com",
            "videos.pexels.com",
            "player.vimeoexternal.com",
            "www.pexels.com",
        }
    ),
    "pixabay": frozenset({"cdn.pixabay.com"}),
}

#: Each provider's licence by slug: SPDX id plus commercial, redistribution
#: and modification use. Both provider licences allow all three; the flags
#: still guard the fetch and the pre-publish gate for licences no provider
#: covers.
LICENSES: dict[str, dict[str, Any]] = {
    "pexels": {
        "slug": "pexels",
        "spdx": "LicenseRef-Pexels-License",
        "commercial_use": True,
        "redistribution": True,
        "modification": True,
    },
    "pixabay": {
        "slug": "pixabay",
        "spdx": "LicenseRef-Pixabay-Content-License",
        "commercial_use": True,
        "redistribution": True,
        "modification": True,
    },
}

#: The fail-closed licence for bytes no provider covers.
UNKNOWN_LICENSE: dict[str, Any] = {
    "slug": "unknown",
    "spdx": "LicenseRef-Stock-Unknown-License",
    "commercial_use": False,
    "redistribution": False,
    "modification": False,
}

KINDS = ("video", "image", "audio")
ORIENTATIONS = ("landscape", "portrait", "square")
#: Pixabay's image orientation vocabulary; square has no equivalent, so it
#: searches every orientation instead of refusing the request.
PIXABAY_ORIENTATIONS = {"landscape": "horizontal", "portrait": "vertical"}

#: One injected HTTP call: URL plus headers in, raw bytes out. Tests stub it
#: with synthetic provider payloads; the default below hits the network.
HttpGet = Callable[[str, dict[str, str]], bytes]


class StockError(Exception):
    """One failed stock call: the provider or URL, and what went wrong."""


def _http_get(url: str, headers: dict[str, str]) -> bytes:
    """One provider GET over the network, raw bytes out."""
    request = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        raise StockError(f"{url}: the provider answered status {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise StockError(f"{url}: unreachable ({exc.reason})") from exc


def _slug_or_none(item: Mapping[str, Any]) -> str | None:
    """An explicit licence slug the provider sent, or nothing to default."""
    slug = item.get("license")
    return slug if isinstance(slug, str) and slug else None


def license_for(provider: str, url: str | None = None, slug: str | None = None) -> dict[str, Any]:
    """The licence entry covering a hit: the provider's, unless an explicit
    slug the provider sent names another entry, or the file URL sits on no
    host the provider licences — both fail closed to the unknown licence."""
    if slug is not None:
        entry = LICENSES.get(slug)
        return dict(entry) if entry is not None else dict(UNKNOWN_LICENSE)
    if url is not None:
        host = urllib.parse.urlsplit(url).hostname or ""
        if host not in LICENSED_HOSTS.get(provider, frozenset()):
            return dict(UNKNOWN_LICENSE)
    entry = LICENSES.get(provider)
    if entry is None:
        raise StockError(f"unknown provider {provider!r}: expected pexels or pixabay")
    return dict(entry)


def check_commercial(entry: Mapping[str, Any], commercial: bool) -> None:
    """Refuse a hit whose licence forbids commercial use, naming the licence."""
    if commercial and entry.get("commercial_use") is not True:
        name = str(entry.get("spdx") or entry.get("slug") or "unknown")
        raise StockError(f"commercial use refused: the {name} licence forbids it")


def check_usage(entry: Mapping[str, Any], commercial: bool, network: bool, modify: bool) -> None:
    """Refuse a use the licence entry forbids, naming the SPDX and restriction.

    One truth table: commercial needs ``commercial_use``, network needs
    ``redistribution``, modify needs ``modification``. A missing flag fails
    closed, so a record without the flag blocks instead of passing.
    """
    wants = (
        (commercial, "commercial_use", "commercial use"),
        (network, "redistribution", "network redistribution"),
        (modify, "modification", "modification"),
    )
    for wanted, flag, label in wants:
        if wanted and entry.get(flag) is not True:
            name = str(entry.get("spdx") or entry.get("slug") or "unknown")
            raise StockError(f"{label} refused: the {name} licence forbids it")


def _check_search_args(query: str, kind: str, orientation: str | None, page: int) -> None:
    """The search inputs as types and ranges, before any key is touched."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("the piece has no query")
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if orientation is not None and orientation not in ORIENTATIONS:
        raise ValueError(f"orientation must be one of {', '.join(ORIENTATIONS)}")
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise ValueError("page must be an integer of at least 1")


def _get_json(url: str, headers: dict[str, str], get: HttpGet) -> Any:
    """One provider call decoded as JSON, with the endpoint in the error."""
    try:
        return json.loads(get(url, headers).decode("utf-8"))
    except StockError:
        raise
    except (ValueError, UnicodeDecodeError) as exc:
        raise StockError(f"{url}: the provider answered no JSON ({exc})") from exc
    except Exception as exc:
        raise StockError(f"{url}: the call failed ({exc})") from exc


def _best_pexels_file(files: Any) -> dict[str, Any]:
    """The richest MP4 rendition of a Pexels video, or an empty mapping."""
    best: dict[str, Any] = {}
    for entry in files if isinstance(files, list) else []:
        if not isinstance(entry, dict):
            continue
        if entry.get("file_type") != "video/mp4" or not entry.get("link"):
            continue
        width = entry.get("width") if isinstance(entry.get("width"), int) else 0
        best_width = best.get("width") if isinstance(best.get("width"), int) else 0
        if width >= best_width:
            best = entry
    return best


#: The widest proxy the edit bench pulls: 720p stays light while the heavy
#: file waits for the final render.
PROXY_VIDEO_MAX_WIDTH = 1280


def _proxy_pexels_file(files: Any) -> dict[str, Any]:
    """The lightweight MP4 rendition of a Pexels video, or an empty mapping.

    The richest rendition at most 1280 wide; when every rendition is wider,
    the smallest one, so the edit bench never pulls the heavy file.
    """
    best: dict[str, Any] = {}
    smallest: dict[str, Any] = {}
    for entry in files if isinstance(files, list) else []:
        if not isinstance(entry, dict):
            continue
        if entry.get("file_type") != "video/mp4" or not entry.get("link"):
            continue
        width = entry.get("width") if isinstance(entry.get("width"), int) else 0
        small_width = smallest.get("width")
        if not isinstance(small_width, int) or width < small_width:
            smallest = entry
        if width <= PROXY_VIDEO_MAX_WIDTH:
            best_width = best.get("width") if isinstance(best.get("width"), int) else 0
            if width >= best_width:
                best = entry
    return best or smallest


def _pexels_photo_hit(item: dict[str, Any]) -> dict[str, Any]:
    """One Pexels photo as a hit: provider, id, URLs, dimensions, licence."""
    sources = item.get("src") if isinstance(item.get("src"), dict) else {}
    file_url = str(sources.get("original") or "")
    return {
        "provider": "pexels",
        "id": item.get("id"),
        "page_url": str(item.get("url") or ""),
        "file_url": file_url,
        "proxy_url": _proxy_image_url(item),
        "width": item.get("width"),
        "height": item.get("height"),
        "duration": None,
        "license": license_for("pexels", url=file_url, slug=_slug_or_none(item)),
    }


def _pexels_video_hit(item: dict[str, Any]) -> dict[str, Any]:
    """One Pexels video as a hit: provider, id, URLs, duration, licence."""
    rendition = _best_pexels_file(item.get("video_files"))
    file_url = str(rendition.get("link") or "")
    proxy = _proxy_pexels_file(item.get("video_files"))
    return {
        "provider": "pexels",
        "id": item.get("id"),
        "page_url": str(item.get("url") or ""),
        "file_url": file_url,
        "proxy_url": str(proxy.get("link") or ""),
        "width": rendition.get("width", item.get("width")),
        "height": rendition.get("height", item.get("height")),
        "duration": item.get("duration"),
        "license": license_for("pexels", url=file_url, slug=_slug_or_none(item)),
    }


def _pexels_search(
    query: str, kind: str, orientation: str | None, page: int, key: str, get: HttpGet
) -> list[dict[str, Any]]:
    """One Pexels catalogue call: photos for images, videos for video."""
    endpoint = PEXELS_PHOTOS_URL if kind == "image" else PEXELS_VIDEOS_URL
    params = {"query": query, "per_page": str(PER_PAGE), "page": str(page)}
    if orientation is not None:
        params["orientation"] = orientation
    payload = _get_json(
        f"{endpoint}?{urllib.parse.urlencode(params)}",
        {"Authorization": key},
        get,
    )
    items = payload.get("photos" if kind == "image" else "videos")
    if not isinstance(items, list):
        raise StockError(f"{endpoint}: the provider answered no hits list")
    parse = _pexels_photo_hit if kind == "image" else _pexels_video_hit
    return [parse(item) for item in items if isinstance(item, dict)]


def _best_pixabay_rendition(videos: Any) -> dict[str, Any]:
    """The richest Pixabay rendition, large first, or an empty mapping."""
    if not isinstance(videos, dict):
        return {}
    for size in ("large", "medium", "small", "tiny"):
        rendition = videos.get(size)
        if isinstance(rendition, dict) and rendition.get("url"):
            return rendition
    return {}


def _proxy_pixabay_rendition(videos: Any) -> dict[str, Any]:
    """The lightweight Pixabay rendition: medium (720p) first, then smaller.

    Falls back to large only when it is the sole rendition, so the edit
    bench pulls a light file whenever the catalogue offers one.
    """
    if not isinstance(videos, dict):
        return {}
    for size in ("medium", "small", "tiny", "large"):
        rendition = videos.get(size)
        if isinstance(rendition, dict) and rendition.get("url"):
            return rendition
    return {}


def _proxy_image_url(item: dict[str, Any]) -> str:
    """The sample image URL of a photo hit: a smaller Pexels src variant, or
    Pixabay's preview, so stills edit from a muestra instead of the heavy."""
    src = item.get("src")
    if isinstance(src, dict):
        for key in ("medium", "small", "large", "original"):
            url = src.get(key)
            if isinstance(url, str) and url:
                return url
        return ""
    for key in ("previewURL", "webformatURL", "largeImageURL"):
        url = item.get(key)
        if isinstance(url, str) and url:
            return url
    return ""


def _pixabay_image_hit(item: dict[str, Any]) -> dict[str, Any]:
    """One Pixabay image as a hit: provider, id, URLs, dimensions, licence."""
    file_url = str(item.get("largeImageURL") or item.get("webformatURL") or item.get("previewURL"))
    return {
        "provider": "pixabay",
        "id": item.get("id"),
        "page_url": str(item.get("pageURL") or ""),
        "file_url": file_url,
        "proxy_url": _proxy_image_url(item),
        "width": item.get("imageWidth"),
        "height": item.get("imageHeight"),
        "duration": None,
        "license": license_for("pixabay", url=file_url, slug=_slug_or_none(item)),
    }


def _pixabay_video_hit(item: dict[str, Any]) -> dict[str, Any]:
    """One Pixabay video as a hit: provider, id, URLs, duration, licence."""
    rendition = _best_pixabay_rendition(item.get("videos"))
    file_url = str(rendition.get("url") or "")
    proxy = _proxy_pixabay_rendition(item.get("videos"))
    return {
        "provider": "pixabay",
        "id": item.get("id"),
        "page_url": str(item.get("pageURL") or ""),
        "file_url": file_url,
        "proxy_url": str(proxy.get("url") or ""),
        "width": rendition.get("width"),
        "height": rendition.get("height"),
        "duration": item.get("duration"),
        "license": license_for("pixabay", url=file_url, slug=_slug_or_none(item)),
    }


def _pixabay_search(
    query: str, kind: str, orientation: str | None, page: int, key: str, get: HttpGet
) -> list[dict[str, Any]]:
    """One Pixabay catalogue call: images for images, videos for video."""
    if kind == "image":
        params = {
            "key": key,
            "q": query,
            "image_type": "all",
            "page": str(page),
            "per_page": str(PER_PAGE),
        }
        mapped = PIXABAY_ORIENTATIONS.get(orientation or "")
        if mapped is not None:
            params["orientation"] = mapped
        url = f"{PIXABAY_IMAGES_URL}?{urllib.parse.urlencode(params)}"
        parse = _pixabay_image_hit
    else:
        params = {"key": key, "q": query, "page": str(page), "per_page": str(PER_PAGE)}
        url = f"{PIXABAY_VIDEOS_URL}?{urllib.parse.urlencode(params)}"
        parse = _pixabay_video_hit
    payload = _get_json(url, {}, get)
    items = payload.get("hits")
    if not isinstance(items, list):
        raise StockError(f"{url.split('?')[0]}: the provider answered no hits list")
    return [parse(item) for item in items if isinstance(item, dict)]


def search(
    query: str,
    kind: str = "video",
    orientation: str | None = None,
    page: int = 1,
    pexels_key: str = "",
    pixabay_key: str = "",
    http_get: HttpGet | None = None,
) -> list[dict[str, Any]]:
    """Search both catalogues for one query: Pexels first, then Pixabay.

    Each hit carries provider, id, page and file URLs, width/height or
    duration, and its licence entry. Audio searches return no hits: neither
    provider API serves audio.
    """
    _check_search_args(query, kind, orientation, page)
    if kind == "audio":
        return []
    get = http_get or _http_get
    hits = _pexels_search(query, kind, orientation, page, pexels_key, get)
    hits.extend(_pixabay_search(query, kind, orientation, page, pixabay_key, get))
    return hits


def proxy_url_for(hit: Mapping[str, Any]) -> str:
    """The lightweight URL a hit edits from: its proxy, else its heavy file.

    Falls back to the heavy ``file_url`` when the catalogues offered no
    lighter rendition, so the edit bench always has a URL to pull.
    """
    proxy = hit.get("proxy_url")
    if isinstance(proxy, str) and proxy:
        return proxy
    heavy = hit.get("file_url")
    return heavy if isinstance(heavy, str) else ""


def fetch_bytes(url: str, key: str, http_get: HttpGet | None = None) -> bytes:
    """Download one file, sending the provider key as the Authorization
    header; providers that need no header for files ignore it."""
    if not isinstance(url, str) or not url:
        raise StockError("no url to fetch")
    get = http_get or _http_get
    try:
        return get(url, {"Authorization": key})
    except StockError:
        raise
    except Exception as exc:
        raise StockError(f"{url}: the download failed ({exc})") from exc
