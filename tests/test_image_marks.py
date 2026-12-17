"""The image viewer's review marks: a mark mode for points and boxes.

Stdlib unittest over the viewer sources (no browser download in CI): the
index carries the mark controls and no inline script or style, the kit's
review client talks to ``GET /review.json`` and ``POST /review/add`` with the
session token, the main module converts screen points to the still's own
pixels at two scales and only renders what the server confirms, the styles
stay thumb-sized and wrap at phone width, and the example server actually
answers the two review routes it mocks.
"""

from __future__ import annotations

import importlib.util
import json
import re
import threading
import unittest
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
VIEWERS = ROOT / "viewers"
IMAGE = VIEWERS / "image"
KIT = VIEWERS / "_kit"
BASE = KIT / "base.css"
SCRIPT = ROOT / "scripts" / "serve-example.py"
COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")


def read(path: Path) -> str:
    """The file's text, UTF-8."""
    return path.read_text(encoding="utf-8")


def rules(css: str) -> list[tuple[str, str]]:
    """(selector list, body) for every flat rule."""
    return [
        (selector.strip(), body.strip()) for selector, body in RULE.findall(COMMENT.sub("", css))
    ]


def declarations(css: str, selector: str) -> str:
    """The body of the first rule whose selector list contains `selector`."""
    for selectors, body in rules(css):
        if selector in [part.strip() for part in selectors.split(",")]:
            return body
    raise AssertionError(f"no rule for {selector}")


def load_serve_module() -> Any:
    spec = importlib.util.spec_from_file_location("serve_example", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


serve = load_serve_module()


@contextmanager
def running(kind: str) -> Iterator[str]:
    """A server for `kind` on a free port, stopped when the block ends."""
    server = serve.make_server(kind, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def fetch(
    base: str, path: str, headers: dict[str, str] | None = None
) -> tuple[int, bytes, dict[str, str]]:
    request = urllib.request.Request(base + path, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as error:
        return error.code, error.read(), dict(error.headers)


def post(base: str, path: str, data: object) -> tuple[int, bytes]:
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    request = urllib.request.Request(base + path, data=body, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def to_image_pixels(
    natural: tuple[int, int], rect: tuple[float, float, float, float], client: tuple[float, float]
) -> tuple[int, int] | None:
    """The still's own pixels for a screen point, mirroring `toImagePixels`."""
    natural_w, natural_h = natural
    left, top, width, height = rect
    if not width > 0 or not height > 0:
        return None
    x = round((client[0] - left) * natural_w / width)
    y = round((client[1] - top) * natural_h / height)
    if x < 0 or y < 0 or x >= natural_w or y >= natural_h:
        return None
    return (x, y)


class IndexTests(unittest.TestCase):
    """The index carries the mark controls and nothing inline."""

    def setUp(self) -> None:
        self.html = read(IMAGE / "index.html")

    def test_the_marks_section_sits_below_the_still(self) -> None:
        for ident in (
            'id="marks"',
            'id="mark-mode"',
            'id="mark-form"',
            'id="overlay"',
            'id="draft"',
        ):
            with self.subTest(ident=ident):
                self.assertIn(ident, self.html)
        self.assertLess(self.html.index('id="still"'), self.html.index('id="overlay"'))
        self.assertLess(self.html.index('id="stage"'), self.html.index('id="marks"'))

    def test_the_form_names_its_field_and_its_save(self) -> None:
        self.assertIn('<label for="comment">', self.html)
        self.assertIn('id="comment"', self.html)
        self.assertIn('id="mark-save"', self.html)
        self.assertIn('type="submit"', self.html)
        self.assertIn('id="mark-status" role="status"', self.html)
        self.assertIn('id="mark-list"', self.html)
        self.assertIn('id="mark-form" hidden', self.html)

    def test_the_mode_toggle_names_its_pressed_state(self) -> None:
        self.assertIn('id="mark-mode"', self.html)
        self.assertIn('aria-pressed="false"', self.html)

    def test_the_marks_add_no_inline_script_or_style(self) -> None:
        section = self.html[self.html.index('<section id="marks"') : self.html.index("</section>")]
        self.assertNotIn("<style", section)
        self.assertNotIn("style=", section)
        self.assertNotIn("<script", section)
        for tag in re.findall(r"<script[^>]*>", self.html):
            with self.subTest(tag=tag):
                self.assertIn('src="', tag, "every script loads a file")

    def test_styles_and_scripts_come_from_the_kit_only(self) -> None:
        refs = set(re.findall(r'(?:src|href)="([^"]+)"', self.html))
        refs.discard("data:,")
        local = {ref for ref in refs if not ref.startswith(("data:", "#"))}
        self.assertTrue(local)
        self.assertLessEqual(local, {"/kit/base.css", "/kit/grain.js", "./main.js"})
        self.assertIn("/kit/base.css", local)
        self.assertIn("./main.js", local)


class ReviewClientTests(unittest.TestCase):
    """The kit's review client: token in, image marks out, 404/403 aside."""

    def setUp(self) -> None:
        self.source = read(KIT / "review.js")

    def test_the_token_comes_from_the_served_record(self) -> None:
        self.assertIn("export function getToken(record)", self.source)
        self.assertIn("record?.review_token", self.source)

    def test_image_marks_are_read_and_saved_through_the_preview_server(self) -> None:
        self.assertIn("export async function loadImageMarks()", self.source)
        self.assertIn("export async function saveImageMark(x, y, w, h, text)", self.source)
        self.assertIn('fetch("/review.json"', self.source)
        self.assertIn('fetch("/review/add"', self.source)
        self.assertIn('method: "POST"', self.source)
        self.assertIn('"X-Facet-Token"', self.source)
        self.assertIn('"Content-Type": "application/json"', self.source)

    def test_an_old_server_hides_the_controls_instead_of_failing(self) -> None:
        self.assertIn("status === 404 || status === 403", self.source)
        self.assertIn("unavailable: true", self.source)

    def test_a_failed_call_names_its_reason(self) -> None:
        self.assertIn("{ ok: false, status: response.status, error:", self.source)
        self.assertIn("await reason(response)", self.source)

    def test_only_confirmed_marks_count(self) -> None:
        self.assertIn("data?.mark", self.source)
        self.assertIn('"the server answered no mark"', self.source)

    def test_image_marks_carry_integer_pixels(self) -> None:
        self.assertIn("Number.isInteger(value) || value < 0", self.source)
        self.assertIn("return { x: mark.x, y: mark.y,", self.source)
        self.assertIn("w: mark.w, h: mark.h, text: mark.text };", self.source)

    def test_saved_image_marks_post_pixels(self) -> None:
        self.assertIn("JSON.stringify({ x, y, w, h, text })", self.source)

    def test_the_old_time_marks_stay_untouched(self) -> None:
        self.assertIn("export async function saveMark(t_s, text)", self.source)
        self.assertIn("JSON.stringify({ t_s, text })", self.source)

    def test_the_client_needs_no_document(self) -> None:
        for token in ("document.", "window.", "getElementById", "querySelector"):
            with self.subTest(token=token):
                self.assertNotIn(token, self.source)


class MainTests(unittest.TestCase):
    """The image viewer wires the mark mode to the server's answer."""

    def setUp(self) -> None:
        self.main = read(IMAGE / "main.js")

    def test_the_marks_wire_takes_the_stage_and_the_still(self) -> None:
        self.assertIn(
            'import { getToken, loadImageMarks, saveImageMark } from "/kit/review.js";', self.main
        )
        self.assertIn("getToken(record);", self.main)
        self.assertIn("wireMarks(stage, image);", self.main)
        self.assertIn("function wireMarks(stage, image) {", self.main)

    def test_a_screen_point_lands_in_the_stills_own_pixels(self) -> None:
        self.assertIn("export function toImagePixels(image, clientX, clientY) {", self.main)
        self.assertIn("image.getBoundingClientRect()", self.main)
        self.assertIn("image.naturalWidth", self.main)
        self.assertIn("image.naturalHeight", self.main)
        self.assertIn("Math.round(", self.main)

    def test_a_point_outside_the_still_is_no_pixel(self) -> None:
        self.assertIn("x >= image.naturalWidth || y >= image.naturalHeight", self.main)
        self.assertIn("return null;", self.main)

    def test_the_conversion_at_fit_scale(self) -> None:
        self.assertEqual(to_image_pixels((1344, 768), (0, 0, 672, 384), (336, 192)), (672, 384))

    def test_the_conversion_at_one_to_one_scale(self) -> None:
        self.assertEqual(to_image_pixels((1344, 768), (0, 0, 1344, 768), (100, 200)), (100, 200))

    def test_the_conversion_rounds_and_refuses_the_outside(self) -> None:
        self.assertEqual(to_image_pixels((320, 200), (10, 20, 160, 100), (11, 21)), (2, 2))
        self.assertIsNone(to_image_pixels((320, 200), (10, 20, 160, 100), (9, 21)))
        self.assertIsNone(to_image_pixels((320, 200), (10, 20, 320, 200), (330, 21)))
        self.assertIsNone(to_image_pixels((320, 200), (10, 20, 320, 200), (11, 220)))
        self.assertIsNone(to_image_pixels((320, 200), (10, 20, 0, 0), (11, 21)))

    def test_a_tap_is_a_point_and_a_drag_is_a_box(self) -> None:
        self.assertIn("if (moved < DRAG_SLOP) {", self.main)
        self.assertIn("pending = { x: point.x, y: point.y, w: 0, h: 0 };", self.main)
        self.assertIn("saveImageMark(box.x, box.y, box.w, box.h, text)", self.main)

    def test_the_box_being_drawn_shows_over_the_still(self) -> None:
        self.assertIn('document.getElementById("draft")', self.main)
        self.assertIn("draft.hidden = false;", self.main)
        self.assertIn("draft.style.left", self.main)

    def test_only_a_confirmed_mark_reaches_the_still(self) -> None:
        self.assertIn("reviewMarks = fresh.marks;", self.main)
        self.assertIn("renderMarks(image);", self.main)
        self.assertIn('document.getElementById("mark-list")', self.main)
        self.assertIn('document.getElementById("overlay")', self.main)
        self.assertIn("box.style.left = `${(mark.x / image.naturalWidth) * 100}%`;", self.main)
        self.assertNotIn("renderMarks([...reviewMarks", self.main)

    def test_mark_mode_leaves_zoom_and_pan_to_the_mode_off(self) -> None:
        self.assertIn("if (markMode) return;", self.main)
        self.assertIn('stage.classList.toggle("fit")', self.main)
        self.assertIn("if (drag !== null && !drag.moved) toggleFit(stage);", self.main)
        self.assertIn('if (event.key !== "z" && event.key !== "Z") return;', self.main)

    def test_a_failed_save_keeps_the_text_and_says_why(self) -> None:
        self.assertIn("`mark not saved: ${result.error}`", self.main)
        cleared = self.main.index('input.value = "";')
        confirmed = self.main.index("reviewMarks = fresh.marks;")
        self.assertLess(confirmed, cleared, "the text clears only with a confirmed mark")

    def test_an_old_server_hides_the_section_and_the_viewer_keeps_working(self) -> None:
        self.assertIn("section.hidden = true;", self.main)
        self.assertIn("loadImageMarks().then((result) => {", self.main)
        self.assertIn("result.unavailable", self.main)


class StyleTests(unittest.TestCase):
    """Thumb-sized controls that wrap at phone width, never fixed."""

    def setUp(self) -> None:
        self.css = read(BASE)

    def test_every_mark_control_is_thumb_sized(self) -> None:
        body = declarations(self.css, "#image .marks button")
        self.assertIn("min-width: 44px", body)
        self.assertIn("min-height: 44px", body)
        self.assertIn("min-height: 44px", declarations(self.css, "#image .marks input"))

    def test_the_form_wraps_without_scrolling_sideways(self) -> None:
        form = declarations(self.css, "#image .marks form")
        self.assertIn("flex-wrap: wrap", form)
        self.assertIn("max-width: 100%", form)
        entry = declarations(self.css, "#image .marks input")
        self.assertIn("min-width: 0", entry)
        self.assertIn("max-width: 100%", entry)
        self.assertIn("overflow-wrap: anywhere", declarations(self.css, "#image .marks li"))
        self.assertIn("overflow-x: hidden", declarations(self.css, "#image .marks ul"))

    def test_the_boxes_ride_the_still(self) -> None:
        overlay = declarations(self.css, "#image #overlay")
        self.assertIn("position: absolute", overlay)
        self.assertIn("pointer-events: none", overlay)
        box = declarations(self.css, "#image .markbox")
        self.assertIn("position: absolute", box)
        self.assertIn("1px solid var(--hueso)", box)
        self.assertIn("position: absolute", declarations(self.css, "#image #draft"))

    def test_the_form_sits_in_the_flow_never_fixed(self) -> None:
        for selector, body in rules(self.css):
            if ".marks" in selector or "#overlay" in selector or ".markbox" in selector:
                with self.subTest(selector=selector):
                    self.assertNotIn("position: fixed", body)
                    self.assertNotIn("position: sticky", body)

    def test_only_the_kit_tokens_paint_the_marks(self) -> None:
        for selector, body in rules(self.css):
            if ".marks" in selector or "#overlay" in selector or ".markbox" in selector:
                with self.subTest(selector=selector):
                    self.assertIsNone(
                        re.search(r"#[0-9a-fA-F]{3,8}(?![0-9a-zA-Z_-])", body),
                        "a hex colour outside the tokens",
                    )
                    self.assertNotIn("rgb(", body)


class ReviewMarkTests(unittest.TestCase):
    """The mark an image review POST carries, before any server runs."""

    def test_pixels_and_some_text_make_a_mark(self) -> None:
        self.assertEqual(
            serve.review_mark_of({"x": 10, "y": 20, "w": 30, "h": 40, "text": "dust"}),
            {"x": 10, "y": 20, "w": 30, "h": 40, "text": "dust"},
        )

    def test_a_point_with_no_extent_makes_a_mark(self) -> None:
        self.assertEqual(
            serve.review_mark_of({"x": 10, "y": 20, "w": 0, "h": 0, "text": "dust"}),
            {"x": 10, "y": 20, "w": 0, "h": 0, "text": "dust"},
        )

    def test_a_missing_coord_or_blank_text_is_no_mark(self) -> None:
        for data in (
            {"x": 10, "y": 20, "w": 30, "text": "dust"},
            {"x": 10, "y": 20, "w": 30, "h": 40, "text": "  "},
            {"x": -1, "y": 20, "w": 30, "h": 40, "text": "dust"},
            {"x": 10.5, "y": 20, "w": 30, "h": 40, "text": "dust"},
            {"x": True, "y": 20, "w": 30, "h": 40, "text": "dust"},
            {"x": 10, "y": 20, "w": 30, "h": 40},
            {"x": 10, "y": 20, "w": 30, "h": "tall", "text": "dust"},
            None,
            [],
        ):
            with self.subTest(data=data):
                self.assertIsNone(serve.review_mark_of(data))

    def test_a_time_and_some_text_still_make_a_mark(self) -> None:
        self.assertEqual(
            serve.review_mark_of({"t_s": 1.2, "text": "sibilance"}),
            {"t_s": 1.2, "text": "sibilance"},
        )


class ReviewRoutesTests(unittest.TestCase):
    """The example server answers the two review routes it mocks."""

    def setUp(self) -> None:
        serve.REVIEW_MARKS.clear()
        self.missing = serve.REVIEW_MISSING
        serve.REVIEW_MISSING = False

    def tearDown(self) -> None:
        serve.REVIEW_MARKS.clear()
        serve.REVIEW_MISSING = self.missing

    def test_the_list_starts_empty_and_answers_json(self) -> None:
        with running("image") as base:
            status, body, headers = fetch(base, "/review.json")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual(json.loads(body), {"marks": []})

    def test_a_saved_mark_appears_on_the_next_list(self) -> None:
        with running("image") as base:
            status, body = post(
                base, "/review/add", {"x": 10, "y": 20, "w": 30, "h": 40, "text": "dust"}
            )
            self.assertEqual(status, 200)
            self.assertEqual(
                json.loads(body),
                {"mark": {"x": 10, "y": 20, "w": 30, "h": 40, "text": "dust"}},
            )
            status, body, _ = fetch(base, "/review.json")
            self.assertEqual(status, 200)
            self.assertEqual(
                json.loads(body), {"marks": [{"x": 10, "y": 20, "w": 30, "h": 40, "text": "dust"}]}
            )

    def test_the_token_header_travels_with_both_calls(self) -> None:
        headers = {"X-Facet-Token": "session-1"}
        with running("image") as base:
            status, _ = post(base, "/review/add", {"x": 1, "y": 2, "w": 0, "h": 0, "text": "spot"})
            self.assertEqual(status, 200)
            status, body, _ = fetch(base, "/review.json", headers)
            self.assertEqual(status, 200)
            self.assertEqual(len(json.loads(body)["marks"]), 1)

    def test_a_mark_without_pixels_or_text_is_a_400(self) -> None:
        with running("image") as base:
            for data in (
                {"x": 10, "y": 20, "w": 30, "h": 40, "text": "  "},
                {"x": 10, "y": 20, "text": "dust"},
                {"x": 10.5, "y": 20, "w": 0, "h": 0, "text": "dust"},
                b"no-json",
            ):
                with self.subTest(data=data):
                    status, _ = post(base, "/review/add", data)
                    self.assertEqual(status, 400)
            status, body, _ = fetch(base, "/review.json")
            self.assertEqual(json.loads(body), {"marks": []})

    def test_the_missing_flag_turns_both_routes_into_404(self) -> None:
        serve.REVIEW_MISSING = True
        with running("image") as base:
            status, _, _ = fetch(base, "/review.json")
            self.assertEqual(status, 404)
            status, _ = post(
                base, "/review/add", {"x": 10, "y": 20, "w": 0, "h": 0, "text": "dust"}
            )
            self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
