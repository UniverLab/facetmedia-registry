"""The voicecorpus skill teaches separation, consent, reference choice and pitfalls."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "voicecorpus"
SKILL = (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")
README = (PACKAGE / "README.md").read_text(encoding="utf-8")
HEADINGS = ("## When to use", "## Pieces", "## Judging the result", "## Pitfalls")
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200


def _front_matter() -> tuple[dict[str, str], str]:
    first, second, body = SKILL.split("---", 2)
    assert first == ""
    meta: dict[str, str] = {}
    for line in second.strip().splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    return meta, body


def test_front_matter_and_headings() -> None:
    meta, body = _front_matter()
    assert meta["name"] == "voicecorpus"
    assert DESCRIPTION_MIN <= len(meta["description"]) <= DESCRIPTION_MAX
    positions = [body.index(h) for h in HEADINGS]
    assert positions == sorted(positions)


def test_skill_states_purpose_consent_reference_and_profile_use() -> None:
    _meta, body = _front_matter()
    assert "voicecorpus.extract" in body
    assert "never identifies" in body.lower() or "never identify" in body.lower()
    assert "agreed" in body.lower()
    assert "7" in body and "30" in body
    assert "voicestudio.profile" in body
    assert "ref-audio" in body
    assert "listening" in body.lower() or "listen" in body.lower()


def test_readme_documents_contract() -> None:
    assert "24 kHz mono 16-bit PCM" in README
    assert "ecapa-voxceleb" in README
    assert "0f99f2d0ebe89ac095bcc5903c4dd8f72b367286" in README
    assert "89127503" in README
    assert "Apache-2.0" in README
