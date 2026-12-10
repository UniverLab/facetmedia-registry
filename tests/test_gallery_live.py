"""The gallery viewer follows the folder and marks new cards.

Runs the viewer-level contract suite for ``viewers/gallery/main.js``
(``tests/fixtures/gallery-live.test.mjs``): with ``fetch`` and
``localStorage`` faked, it covers the ``/gallery.sig`` polling, the in-place
update, the new marking, the tool button and the storage failure.
"""

from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "gallery-live.test.mjs"


class GalleryLiveTests(unittest.TestCase):
    """The gallery page follows the folder and marks new cards."""

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_gallery_live_contract(self) -> None:
        proc = subprocess.run(
            ["node", "--test", str(FIXTURE)],
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
            cwd=ROOT,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
