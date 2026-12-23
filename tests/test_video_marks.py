"""The video viewer's review marks: a thumb-sized «mark here» control.

Stdlib unittest over the viewer sources (no browser download in CI): the
index carries the mark controls, the tick strip and the seek note with no
inline script or style, the main module saves the tap's second and only
renders what the server confirms, ticks the seek bar and seeks-and-pauses on
a tap, the styles stay thumb-sized and wrap at phone width, and the example
server answers the two review routes it mocks.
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
VIDEO = VIEWERS / "video"
KIT = VIEWERS / "_kit"
BASE = KIT / "base.css"
STYLE = VIDEO / "video.css"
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


class IndexTests(unittest.TestCase):
    """The index carries the mark controls and nothing inline."""

    def setUp(self) -> None:
        self.html = read(VIDEO / "index.html")

    def test_the_marks_list_sits_below_the_clip_controls(self) -> None:
        for ident in (
            'id="clip-controls"',
            'id="mark-ticks"',
            'id="seek-note"',
            'id="marks"',
            'id="mark-here"',
            'id="mark-form"',
        ):
            with self.subTest(ident=ident):
                self.assertIn(ident, self.html)
        self.assertLess(self.html.index('id="clip-controls"'), self.html.index('id="marks"'))
        self.assertLess(self.html.index('id="scrub"'), self.html.index('id="mark-ticks"'))
        self.assertLess(self.html.index('id="mark-ticks"'), self.html.index('id="marks"'))

    def test_the_form_names_its_field_and_its_save(self) -> None:
        self.assertIn('<label for="comment">', self.html)
        self.assertIn('id="comment"', self.html)
        self.assertIn('id="mark-save"', self.html)
        self.assertIn('type="submit"', self.html)
        self.assertIn('id="mark-status" role="status"', self.html)
        self.assertIn('id="mark-list"', self.html)
        self.assertIn('id="mark-form" hidden', self.html)
        self.assertIn('id="seek-note" role="status"', self.html)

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
        self.assertLessEqual(local, {"/kit/base.css", "/kit/grain.js", "./video.css", "./main.js"})
        self.assertIn("/kit/base.css", local)
        self.assertIn("./video.css", local)
        self.assertIn("./main.js", local)


class MainTests(unittest.TestCase):
    """The video viewer wires the tap's second to the server's answer."""

    def setUp(self) -> None:
        self.main = read(VIDEO / "main.js")

    def test_the_marks_wire_takes_the_clip_and_its_lengths(self) -> None:
        self.assertIn('import { getToken, loadMarks, saveMark } from "/kit/review.js";', self.main)
        self.assertIn("getToken(record);", self.main)
        self.assertIn("wireMarks(clip, ui);", self.main)
        self.assertIn("function wireMarks(clip, ui) {", self.main)

    def test_the_tap_captures_the_second_not_the_saving_moment(self) -> None:
        self.assertIn("Math.max(clip.currentTime ?? 0, 0)", self.main)
        self.assertIn("pending = duration > 0 ?", self.main)
        self.assertIn("const at = pending;", self.main)
        self.assertIn("saveMark(at, text)", self.main)

    def test_only_a_confirmed_mark_reaches_the_strip_and_the_list(self) -> None:
        self.assertIn("renderTicks(ui);", self.main)
        self.assertIn("renderMarks(fresh.marks, clip, ui);", self.main)
        self.assertNotIn("renderMarks([...reviewMarks", self.main)
        self.assertIn("tick.style.left", self.main)
        self.assertIn('document.getElementById("mark-list")', self.main)
        self.assertIn('document.getElementById("mark-ticks")', self.main)

    def test_the_list_sorts_by_time_and_hides_when_empty(self) -> None:
        self.assertIn("sort((a, b) => a.t_s - b.t_s)", self.main)
        self.assertIn("list.hidden = reviewMarks.length === 0;", self.main)

    def test_a_tap_seeks_the_clip_there_and_pauses_it(self) -> None:
        self.assertIn('tap.type = "button";', self.main)
        self.assertIn('setAttribute("data-t_s", String(mark.t_s))', self.main)
        self.assertIn("clock(mark.t_s)", self.main)
        self.assertIn("clip.pause();", self.main)
        self.assertIn("duration > 0 ? Math.min(Math.max(mark.t_s, 0),", self.main)
        self.assertIn("Math.max(0, duration - 0.05)) : Math.max(0, mark.t_s);", self.main)

    def test_a_failed_save_keeps_the_text_and_says_why(self) -> None:
        self.assertIn("`mark not saved: ${result.error}`", self.main)
        cleared = self.main.index('input.value = "";')
        confirmed = self.main.index("renderMarks(fresh.marks, clip, ui);")
        self.assertLess(confirmed, cleared, "the text clears only with a confirmed mark")

    def test_an_old_server_hides_the_section_and_the_clip_keeps_playing(self) -> None:
        self.assertIn("section.hidden = true;", self.main)
        self.assertIn("section.hidden = false;", self.main)
        self.assertLess(
            self.main.index("section.hidden = false;"),
            self.main.index("loadMarks().then((result) => {"),
            "a clip unhides its marks section before asking the server",
        )
        self.assertIn("result.unavailable", self.main)

    def test_marks_stay_out_of_the_gif_and_the_unplayable_fallback(self) -> None:
        gif = self.main[self.main.index("function renderGif") :]
        self.assertNotIn("wireMarks", gif)
        self.assertNotIn("loadMarks", gif)
        self.assertIn('document.getElementById("marks").hidden = true;', self.main)

    def test_a_browser_that_cannot_seek_says_so_plainly(self) -> None:
        self.assertIn('document.getElementById("seek-note")', self.main)
        self.assertIn("the browser cannot seek this file", self.main)


class StyleTests(unittest.TestCase):
    """Thumb-sized controls that wrap at phone width, never fixed."""

    def setUp(self) -> None:
        self.base = read(BASE)
        self.css = read(STYLE)

    def test_every_mark_control_is_thumb_sized(self) -> None:
        body = declarations(self.base, ".marks button")
        self.assertIn("min-width: 44px", body)
        self.assertIn("min-height: 44px", body)
        self.assertIn("min-height: 44px", declarations(self.base, ".marks input"))

    def test_the_controls_wrap_instead_of_scrolling_sideways(self) -> None:
        self.assertIn("flex-wrap: wrap", declarations(self.css, "#clip-controls"))

    def test_the_ticks_sit_on_a_relative_strip_two_pixels_wide(self) -> None:
        strip = declarations(self.css, "#mark-ticks")
        self.assertIn("position: relative", strip)
        ticks = declarations(self.css, "#mark-ticks span")
        self.assertIn("position: absolute", ticks)
        self.assertIn("width: 2px", ticks)

    def test_nothing_in_the_viewer_is_fixed_or_sticky(self) -> None:
        for selector, body in rules(self.css):
            with self.subTest(selector=selector):
                self.assertNotIn("position: fixed", body)
                self.assertNotIn("position: sticky", body)

    def test_only_the_kit_tokens_paint_the_ticks_and_the_note(self) -> None:
        for selector in ("#mark-ticks span", "#seek-note"):
            with self.subTest(selector=selector):
                body = declarations(self.css, selector)
                self.assertIsNone(
                    re.search(r"#[0-9a-fA-F]{3,8}(?![0-9a-zA-Z_-])", body),
                    "a hex colour outside the tokens",
                )
                self.assertNotIn("rgb(", body)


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
        with running("video") as base:
            status, body, headers = fetch(base, "/review.json")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual(json.loads(body), {"marks": []})

    def test_a_saved_mark_appears_on_the_next_list(self) -> None:
        with running("video") as base:
            status, body = post(base, "/review/add", {"t_s": 1.2, "text": "muelle suena mal"})
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), {"mark": {"t_s": 1.2, "text": "muelle suena mal"}})
            status, body, _ = fetch(base, "/review.json")
            self.assertEqual(status, 200)
            self.assertEqual(
                json.loads(body), {"marks": [{"t_s": 1.2, "text": "muelle suena mal"}]}
            )

    def test_a_mark_without_time_or_text_is_a_400(self) -> None:
        with running("video") as base:
            for data in ({"t_s": 1.2, "text": "  "}, {"text": "sibilance"}, b"no-json"):
                with self.subTest(data=data):
                    status, _ = post(base, "/review/add", data)
                    self.assertEqual(status, 400)
            status, body, _ = fetch(base, "/review.json")
            self.assertEqual(json.loads(body), {"marks": []})

    def test_the_missing_flag_turns_both_routes_into_404(self) -> None:
        serve.REVIEW_MISSING = True
        with running("video") as base:
            status, _, _ = fetch(base, "/review.json")
            self.assertEqual(status, 404)
            status, _ = post(base, "/review/add", {"t_s": 1.2, "text": "sibilance"})
            self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
