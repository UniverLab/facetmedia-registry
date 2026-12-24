"""The instagram verify answer: the read-back of a receipt's post, against the fake Graph.

The fake Instagram Graph on 127.0.0.1 answers the media read and the children
read. The token comes from a stub; nothing touches the network or ~/.facet.
"""

from __future__ import annotations

import importlib
import json
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from instagram_fakes import FakeGraph, fake_graph, meta_error

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "instagram"))

FAKE_TOKEN = "IGQVJ-fake-verify-token-0123456789"
MEDIA = "V-MEDIA"
PERMALINK = "https://www.instagram.com/p/VERIFY/"
CAPTION = "La escuadra del laboratorio. #taller"
MEDIA_PATH = f"/v27.0/{MEDIA}"
CHILDREN_PATH = f"/v27.0/{MEDIA}/children"
MISSING = (100, 33)
MODULES = ("instagram_verify", "instagram_post", "instagram_storage", "instagram_client")


def _stub_sdk() -> types.ModuleType:
    """The runner SDK stand-in: a request carries its inputs and the receipt's post."""
    stub = types.ModuleType("facet_runner_sdk")

    class Request:
        def __init__(self, inputs: dict[str, Any], post: dict[str, Any]) -> None:
            self.inputs = inputs
            self.post = post
            self.sources: list[dict[str, Any]] = []
            self.depth = "quick"

    def secret(name: str) -> str:
        raise KeyError(f"secret {name} is not set")

    vars(stub).update(Request=Request, secret=secret)
    return stub


def _load_verify() -> types.ModuleType:
    """The package's verify module, loaded fresh against this file's SDK stand-in."""
    sys.modules["facet_runner_sdk"] = _stub_sdk()
    for name in MODULES:
        sys.modules.pop(name, None)
    return importlib.import_module("instagram_verify")


VERIFY = _load_verify()
CLIENT = sys.modules["instagram_client"]
POST = sys.modules["instagram_post"]
Request = vars(sys.modules["facet_runner_sdk"])["Request"]


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGraph]:
    """A fake Graph with a token stored; the media is unread until a test routes it."""
    monkeypatch.setattr(POST, "_token", lambda: FAKE_TOKEN)
    with fake_graph() as fake:
        monkeypatch.setattr(CLIENT, "API_BASE", fake.url)
        yield fake


def _request(caption: str = CAPTION, state: str = "published", post_id: str = MEDIA) -> Any:
    post = {"state": state, "posts": [{"id": post_id, "url": PERMALINK}]}
    return Request({"caption": caption}, post)


def _route_media(graph: FakeGraph, **fields: Any) -> None:
    """The media read answers the given fields; the permalink and caption default to the piece's."""
    body: dict[str, Any] = {"permalink": PERMALINK, "media_type": "IMAGE", "caption": CAPTION}
    body.update(fields)
    graph.route("GET", MEDIA_PATH, body)


def _route_children(graph: FakeGraph, count: int) -> None:
    graph.route("GET", CHILDREN_PATH, {"data": [{"id": f"C-{n}"} for n in range(count)]})


def _entry(file: str) -> dict[str, Any]:
    return {"file": file, "alt": None}


def test_a_published_post_answers_published_with_its_one_media_entry(graph: FakeGraph) -> None:
    _route_media(graph)
    answer = VERIFY.verify_answer(_request())
    assert answer == {"state": "published", "media": [_entry(MEDIA)]}


def test_a_media_id_that_does_not_exist_yet_answers_processing(graph: FakeGraph) -> None:
    graph.route("GET", MEDIA_PATH, meta_error("not yet", code=100, subcode=33), status=400)
    answer = VERIFY.verify_answer(_request())
    assert answer == {"state": "processing", "media": [_entry(MEDIA)]}


def test_a_code_100_with_another_subcode_is_raised(graph: FakeGraph) -> None:
    graph.route("GET", MEDIA_PATH, meta_error("bad field", code=100, subcode=1), status=400)
    with pytest.raises(CLIENT.InstagramError) as caught:
        VERIFY.verify_answer(_request())
    assert (caught.value.code, caught.value.subcode) == (100, 1)


def test_a_receipt_of_unknown_state_answers_unknown_and_reads_nothing(graph: FakeGraph) -> None:
    answer = VERIFY.verify_answer(_request(state="unknown"))
    assert answer == {"state": "unknown", "media": [_entry(MEDIA)]}
    assert graph.requests == []


def test_a_caption_that_differs_answers_unknown_without_raising(graph: FakeGraph) -> None:
    _route_media(graph, caption="Otra leyenda")
    answer = VERIFY.verify_answer(_request())
    assert answer == {"state": "unknown", "media": [_entry(MEDIA)]}


def test_captions_compare_after_crlf_and_outer_whitespace_are_normalised(graph: FakeGraph) -> None:
    _route_media(graph, caption=f"  {CAPTION}\r\n")
    assert VERIFY.verify_answer(_request(caption=CAPTION))["state"] == "published"


def test_without_a_piece_caption_in_the_inputs_the_caption_is_not_compared(
    graph: FakeGraph,
) -> None:
    _route_media(graph, caption="Otra leyenda")
    request = Request({}, {"state": "published", "posts": [{"id": MEDIA, "url": PERMALINK}]})
    assert VERIFY.verify_answer(request) == {"state": "published", "media": [_entry(MEDIA)]}


def test_a_missing_instagram_caption_differs_from_a_piece_caption(graph: FakeGraph) -> None:
    _route_media(graph, caption=None)
    assert VERIFY.verify_answer(_request())["state"] == "unknown"


def test_the_token_never_appears_in_the_answer(graph: FakeGraph) -> None:
    _route_media(graph, caption="Otra leyenda")
    answer = VERIFY.verify_answer(_request())
    assert FAKE_TOKEN not in json.dumps(answer)


def test_a_readable_media_without_a_permalink_answers_processing(graph: FakeGraph) -> None:
    _route_media(graph, permalink=None)
    answer = VERIFY.verify_answer(_request())
    assert answer == {"state": "processing", "media": [_entry(MEDIA)]}


def test_a_carousel_answers_one_media_entry_per_child_from_instagram(graph: FakeGraph) -> None:
    _route_media(graph, media_type="CAROUSEL_ALBUM")
    _route_children(graph, 3)
    answer = VERIFY.verify_answer(_request())
    assert answer["state"] == "published"
    assert answer["media"] == [_entry("C-0"), _entry("C-1"), _entry("C-2")]


def test_a_carousel_whose_children_are_not_yet_there_answers_processing(graph: FakeGraph) -> None:
    _route_media(graph, media_type="CAROUSEL_ALBUM")
    graph.route("GET", CHILDREN_PATH, meta_error("not yet", code=100, subcode=33), status=400)
    answer = VERIFY.verify_answer(_request())
    assert answer == {"state": "processing", "media": [_entry(MEDIA)]}


def test_malformed_children_are_refused(graph: FakeGraph) -> None:
    _route_media(graph, media_type="CAROUSEL_ALBUM")
    graph.route("GET", CHILDREN_PATH, {"data": [{"name": "no id"}]})
    with pytest.raises(ValueError, match="not a list of media ids"):
        VERIFY.verify_answer(_request())


@pytest.mark.parametrize(
    ("media_type", "expected"),
    [("IMAGE", 1), ("REELS", 1), ("STORY", 1)],
)
def test_a_single_media_type_answers_one_entry(
    graph: FakeGraph, media_type: str, expected: int
) -> None:
    _route_media(graph, media_type=media_type)
    answer = VERIFY.verify_answer(_request())
    assert answer["media"] == [_entry(MEDIA)] * expected
    assert answer["state"] == "published"


def test_a_receipt_that_names_no_post_is_refused(graph: FakeGraph) -> None:
    request = Request({"caption": CAPTION}, {"state": "published", "posts": []})
    with pytest.raises(ValueError, match="the receipt names no posts"):
        VERIFY.verify_answer(request)
    assert graph.requests == []
