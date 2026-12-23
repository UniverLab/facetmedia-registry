"""The dimension, motion and review rules paraphrased from the teardown skill.

The cad, blender and hyperframes skills each carry a few rules rewritten in
facet's own words from the ``SKILL.md`` of
``https://github.com/elvarofficial/teardown`` at commit ``a91262a`` (MIT).
These tests pin the distinctive phrases so that removing a rule sentence
fails, cap each ``SKILL.md``'s growth at 20 lines over the base, and pin
the ``sources.md`` attribution rows.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("cad", "blender", "hyperframes")
SOURCE_REPO = "https://github.com/elvarofficial/teardown"
SOURCE_COMMIT = "a91262a"
SOURCE_AUTHOR = "elvarofficial"
MAX_SKILL_GROWTH_LINES = 20


def _skill(name: str) -> str:
    return (ROOT / "packages" / name / "skill" / "SKILL.md").read_text(encoding="utf-8")


def _flat(name: str) -> str:
    """The skill body with every run of whitespace collapsed, for phrases."""
    return " ".join(_skill(name).split())


def _sources(name: str) -> str:
    return (ROOT / "packages" / name / "skill" / "references" / "sources.md").read_text(
        encoding="utf-8"
    )


def _base_lines(relative: str) -> int:
    """Line count of a file at the base ref, trying origin/main then main."""
    for ref in ("origin/main", "main"):
        try:
            out = subprocess.run(
                ["git", "show", f"{ref}:{relative}"],
                cwd=ROOT,
                check=True,
                capture_output=True,
                text=True,
            )
        except subprocess.CalledProcessError:
            continue
        return len(out.stdout.splitlines())
    raise AssertionError(f"no base ref found for {relative}")


def test_cad_skill_states_real_dimensions_and_worked_case() -> None:
    """Bore, stroke, teeth and links first, each defined once, hand-checked."""
    flat = _flat("cad")
    assert "get the real numbers first" in flat
    assert "define each once as a constant" in flat
    assert "Check at least one derived number by hand" in flat
    assert "32 teeth at module 4 mm" in flat
    assert "128 mm pitch diameter" in flat
    assert "201 mm rack" in flat


def test_blender_skill_states_mechanism_rules() -> None:
    """Real reference, one input, open working part, framing, accent, DATA fix."""
    flat = _flat("blender")
    assert "build against a real reference" in flat
    assert "Drive every pose and readout from one input" in flat
    assert "nothing derived keyframed by hand" in flat
    assert "Open, cut or isolate the part doing the work" in flat
    assert "three-quarter view along" in flat
    assert "one accent colour" in flat
    assert "changing a number in the `DATA` parameter block" in flat
    assert "never by hiding them with the camera" in flat


def test_hyperframes_skill_states_timeline_authoring_judging() -> None:
    """One shared timeline, readable holds and margins, one still per beat."""
    flat = _flat("hyperframes")
    assert "single timeline" in flat
    assert "never a time typed twice" in flat
    assert "1 s for a short phrase plus 0.25 s" in flat
    assert "60 px" in flat
    assert "first frame already show the subject" in flat
    assert "review one still per timeline beat" in flat
    assert "a full pass finds nothing" in flat


def test_each_skill_grew_by_at_most_20_lines() -> None:
    """Text-only budget: no SKILL.md may grow past the 20-line cap; unchanged is fine."""
    for name in PACKAGES:
        relative = f"packages/{name}/skill/SKILL.md"
        base = _base_lines(relative)
        now = len((ROOT / relative).read_text(encoding="utf-8").splitlines())
        assert now - base <= MAX_SKILL_GROWTH_LINES, (name, base, now)


def test_each_sources_row_names_teardown_commit_and_mit() -> None:
    """Attribution lives in sources.md: repo, commit, author and licence."""
    for name in PACKAGES:
        sources = _sources(name)
        assert SOURCE_REPO in sources, name
        assert SOURCE_COMMIT in sources, name
        assert SOURCE_AUTHOR in sources, name
        assert "MIT" in sources, name
        assert "Paraphrased; no wording copied" in sources, name


def test_skills_do_not_compare_facet_with_another_product() -> None:
    """The skill prose teaches facet's rules; attribution stays in sources.md."""
    for name in PACKAGES:
        assert "teardown" not in _skill(name).lower(), name
