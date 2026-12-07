"""The ``canvas.review`` lifecycle: announce the address, wait for the person.

Stdlib only. ``run_review`` starts the session server on a free loopback
port, prints its address the way facet shows whole and opens (the
``announce_url`` channel when it accepts the local address, the same
marker direct when it does not), and blocks until the person presses
``Done`` or the server has been idle for 30 minutes. ``serve_asset``
is the same server for the gallery's ``serve`` verb: no announce, the
core polls ``/health`` and hands the address over itself.
"""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from server import CanvasServer, ReviewStore, free_port, new_token, serve_forever

try:
    from facet_runner_sdk import ANNOUNCE_MARKER as SDK_MARKER
    from facet_runner_sdk import announce_url as sdk_announce_url
except ImportError:
    SDK_MARKER = "\x1ffacet-open\x1f"
    sdk_announce_url = None

#: The image suffixes the review accepts, lowercased with the dot.
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".svg"})


def announce(url: str) -> None:
    """Print the session address so facet shows it whole and opens it.

    The runner SDK's ``announce_url`` is tried first; it only accepts
    ``https://`` sign-in addresses, so the loopback review address falls
    back to the same marker direct. Either way facet prints the address
    unmasked and opens it in the browser.
    """
    if sdk_announce_url is not None:
        try:
            sdk_announce_url(url)
            return
        except ValueError:
            pass
    sys.stdout.write(f"{SDK_MARKER}{url}\n")
    sys.stdout.flush()


def check_image(path: Path) -> Path:
    """The review image, resolved and refused unless it is a known suffix."""
    if not path.is_file():
        raise ValueError(f"{path.name}: no such image")
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        raise ValueError(f"{path.name}: review a png, jpg, webp or svg image")
    return path


def run_review(
    image: Path,
    name: str,
    unit: str,
    scale: float,
    origin: list[float],
    out_dir: Path,
    theme: str = "dark",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Serve one review, announce it, and return the tool and its assets."""
    if theme not in ("dark", "light"):
        raise ValueError(f"theme is {theme!r}: dark or light")
    real = check_image(image)
    token = new_token()
    session = CanvasServer(
        real,
        ReviewStore(out_dir, name, real.name, unit, scale, origin),
        token,
        port=free_port(),
        theme=theme,
    )
    announce(session.page_url)
    reason = serve_forever(session)
    context = _AssetContext(name, real, reason, unit, scale, origin, theme)
    return _tool(), _assets(session.store, context)


def serve_asset(asset: Path, port: int, token: str, theme: str = "dark") -> str:
    """Serve the gallery tool for one asset; blocks until ``Done``/idle."""
    if theme not in ("dark", "light"):
        raise ValueError(f"theme is {theme!r}: dark or light")
    real = check_image(asset)
    session = CanvasServer(
        real,
        ReviewStore(real.parent, real.stem, real.name, "px", 1.0, [0.0, 0.0]),
        token,
        port=port,
        theme=theme,
    )
    return serve_forever(session)


@dataclasses.dataclass(frozen=True)
class _AssetContext:
    """What ``_assets`` needs beyond the store: names, units and the theme."""

    name: str
    image: Path
    reason: str
    unit: str
    scale: float
    origin: list[float]
    theme: str = "dark"


def _tool() -> dict[str, Any]:
    """The tool record: Excalidraw at the vendored version."""
    return {"name": "Excalidraw", "version": "0.18.1"}


def _assets(store: ReviewStore, context: _AssetContext) -> list[dict[str, Any]]:
    """The review file and every kept round PNG as run assets."""
    params = {
        "image": str(context.image),
        "name": context.name,
        "unit": context.unit,
        "scale": context.scale,
        "origin": list(context.origin),
        "theme": context.theme,
    }
    shared: dict[str, Any] = {
        "name": context.name,
        "seed": None,
        "inputs": [str(context.image)],
        "params": params,
        "properties": {
            "rounds": len(store.rounds),
            "stopped": context.reason,
            "image": context.image.name,
            "unit": context.unit,
        },
    }
    found = [{**shared, "file": store.review_path.name, "kind": "text", "mime": "application/json"}]
    for entry in store.rounds:
        png = str(entry.get("png") or "")
        if not png:
            continue
        found.append({**shared, "file": png, "kind": "image", "mime": "image/png"})
    return found
