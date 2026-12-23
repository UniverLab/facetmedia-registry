"""The markitdown package runner: instant Office-to-Markdown on CPU.

Written on the runner SDK (``facet_runner_sdk``, copied into every
environment). Four verbs: ``run`` converts the piece's ``source`` (docx,
xlsx or pptx) to Markdown with ``MarkItDown`` and writes ``<name>.md``,
``verify`` checks the converted Markdown's structure (a heading plus a
table or a list — never just non-empty output), ``preview`` writes the
document preview file, ``doctor`` checks the machine (lightweight imports
plus a throwaway conversion) at ``quick`` and ``full`` depth.

The conversion itself is isolated in ``_convert`` so tests can stub the
``markitdown`` SDK while the runner's staging, naming and structure
checks run for real. No models, no GPU, no network: the pinned
``markitdown`` distribution plus its ``docx``/``pptx``/``xlsx`` extras
convert fully offline.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
import json
import re
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from facet_runner_sdk import Request, Runner

runner = Runner()

#: The one capability this package serves.
CAPABILITY = "markitdown.convert"
#: The pinned distribution the package installs; the runner imports it lazily.
PINNED_VERSION = "0.1.10"
#: The fix every failing package check names.
PULL_FIX = "facet pull markitdown"
#: Asset base names must match this, per the manifest.
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
#: A Markdown heading line: 1-6 hashes, a space, then text.
HEADING_RE = re.compile(r"^#{1,6}\s+\S", re.MULTILINE)
#: A Markdown table row: a line starting and ending in pipes.
TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$", re.MULTILINE)
#: A Markdown list item: a bullet or an ordered marker, then text.
LIST_RE = re.compile(r"^\s*(?:[-*+]\s+\S|\d+[.)]\s+\S)", re.MULTILINE)
#: Preview summaries stay on one gallery line.
SUMMARY_MAX = 160
#: The office formats this capability converts.
OFFICE_SUFFIXES = (".docx", ".xlsx", ".pptx")
#: The imports the doctor proves, with the distribution each comes from.
DOCTOR_IMPORTS = (
    ("markitdown", "markitdown"),
    ("mammoth", "mammoth"),
    ("pptx", "python-pptx"),
    ("openpyxl", "openpyxl"),
    ("pandas", "pandas"),
    ("lxml", "lxml"),
)


def _manifest() -> dict[str, Any]:
    """The parsed package.toml, for the tool identity."""
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _tool() -> dict[str, str]:
    """The manifest's tool identity, so records name the real tool."""
    manifest = _manifest()
    return {"name": str(manifest["tool_name"]), "version": str(manifest["version"])}


def _params(inputs: dict[str, Any]) -> dict[str, str]:
    """The conversion's fields: the source path and the asset base name."""
    return {"source": str(inputs.get("source", "")), "name": str(inputs.get("name", ""))}


def _source_path(params: dict[str, str], req: Request) -> Path:
    """The piece's office document, resolved against the piece directory."""
    raw = params["source"].strip()
    if not raw:
        raise ValueError("the piece has no source")
    path = Path(raw)
    if not path.is_absolute():
        path = req.piece_dir / path
    if not path.is_file():
        raise ValueError(f"{path}: no such source")
    if path.suffix.lower() not in OFFICE_SUFFIXES:
        raise ValueError(
            f"{path.name}: markitdown.convert takes docx, xlsx or pptx, "
            f"got {path.suffix or 'no extension'}"
        )
    return path


def _checked_name(params: dict[str, str]) -> str:
    """The asset base name, matching the manifest pattern."""
    name = params["name"].strip()
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"name {name!r}: must match ^[a-z0-9][a-z0-9-]*$")
    return name


def _convert(src: Path) -> str:
    """The office document as Markdown, via the MarkItDown SDK.

    The one place that touches the SDK, so tests stub ``markitdown`` here
    while everything else runs for real.
    """
    markitdown = importlib.import_module("markitdown")
    return str(markitdown.MarkItDown().convert(str(src)).text_content)


def _headings(markdown: str) -> list[str]:
    """Every heading line in the converted Markdown."""
    return HEADING_RE.findall(markdown)


def _has_table(markdown: str) -> bool:
    """Whether any line reads as a Markdown table row."""
    return TABLE_ROW_RE.search(markdown) is not None


def _has_list(markdown: str) -> bool:
    """Whether any line reads as a Markdown list item."""
    return LIST_RE.search(markdown) is not None


def _check_structure(markdown: str) -> list[str]:
    """The structure problems that fail verification; empty means pass.

    Fail-shut: a conversion passes only with at least one ``#`` heading
    AND at least one table row or list item, so a converter that drops the
    document's structure (or returns prose) never verifies.
    """
    problems: list[str] = []
    if not _headings(markdown):
        problems.append("no '# ' heading found: headings were not preserved")
    if not _has_table(markdown) and not _has_list(markdown):
        problems.append("no '| ... |' table row or '- ' list item found")
    return problems


def _measure(markdown: str) -> dict[str, Any]:
    """The structure counts the asset record and verify metrics share."""
    return {
        "chars": len(markdown),
        "lines": len(markdown.splitlines()),
        "headings": len(_headings(markdown)),
        "has_table": _has_table(markdown),
        "has_list": _has_list(markdown),
    }


def _asset_record(
    *, name: str, properties: dict[str, Any], params: dict[str, str], source: Path
) -> dict[str, Any]:
    """One converted asset, matching the runner protocol."""
    return {
        "file": f"{name}.md",
        "name": name,
        "kind": "document",
        "mime": "text/markdown",
        "properties": properties,
        "params": params,
        "seed": None,
        "inputs": [str(source)],
    }


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    """Convert the piece's office document to ``<name>.md``."""
    if req.capability != CAPABILITY:
        raise ValueError(f"unknown capability: {req.capability}")
    params = _params(dict(req.inputs))
    name = _checked_name(params)
    source = _source_path(params, req)
    markdown = _convert(source)
    req.out_dir.mkdir(parents=True, exist_ok=True)
    (req.out_dir / f"{name}.md").write_text(markdown, encoding="utf-8")
    print(f"{name}.md ok ({len(markdown)} chars from {source.name})", flush=True)
    asset = _asset_record(name=name, properties=_measure(markdown), params=params, source=source)
    return {"tool": _tool(), "assets": [asset]}


def _verify_one(path: Path, params: dict[str, str]) -> dict[str, Any]:
    """One Markdown asset passes when its structure survived conversion."""
    thresholds = {"structure": "heading plus table-or-list"}
    try:
        markdown = path.read_text(encoding="utf-8")
    except OSError as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": thresholds,
            "verifier": "markitdown",
        }
    problems = _check_structure(markdown)
    metrics: dict[str, Any] = _measure(markdown)
    if problems:
        metrics["reason"] = "; ".join(problems)
    return {
        "file": path.name,
        "passed": not problems,
        "metrics": metrics,
        "thresholds": thresholds,
        "verifier": "markitdown",
    }


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    """Verify every produced Markdown file's structure, not its existence."""
    if req.capability != CAPABILITY:
        raise ValueError(f"unknown capability: {req.capability}")
    params = _params(dict(req.inputs))
    return {"assets": [_verify_one(Path(path), params) for path in req.assets]}


def _preview_data(markdown: str, name: str) -> dict[str, Any]:
    """The document preview's fields for one converted asset."""
    measured = _measure(markdown)
    summary = (
        f"{name}.md · {measured['headings']} headings · "
        f"{measured['lines']} lines · {measured['chars']} chars"
    )
    return {
        "preview": 1,
        "kind": "document",
        "summary": summary[:SUMMARY_MAX],
        "chars": measured["chars"],
        "lines": measured["lines"],
        "headings": measured["headings"],
        "has_table": measured["has_table"],
        "has_list": measured["has_list"],
    }


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    """Write ``<asset>.preview.json`` for every converted asset."""
    if req.capability != CAPABILITY:
        raise ValueError(f"unknown capability: {req.capability}")
    params = _params(dict(req.inputs))
    name = _checked_name(params)
    entries: list[dict[str, Any]] = []
    for path in req.assets:
        preview_name = f"{path.name}.preview.json"
        data = _preview_data(Path(path).read_text(encoding="utf-8"), name)
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
        entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """One doctor check; every failure names what fixes it."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _version(distribution: str) -> str:
    """The installed version of one distribution, or unknown."""
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _doctor_imports(depth: str) -> dict[str, Any]:
    """The imports the runner leans on, found or loaded by depth."""
    found: list[str] = []
    broken: list[str] = []
    for module_name, distribution in DOCTOR_IMPORTS:
        try:
            if depth == "full":
                importlib.import_module(module_name)
                found.append(f"{module_name} {_version(distribution)}")
            elif importlib.util.find_spec(module_name) is None:
                raise ModuleNotFoundError(f"No module named {module_name!r}")
            else:
                found.append(f"{module_name} {_version(distribution)}")
        except Exception as exc:
            broken.append(f"{module_name}: {exc}")
    detail = "; ".join(broken) if broken else ", ".join(found)
    return _check("imports", not broken, detail, PULL_FIX)


def _doctor_convert(depth: str) -> dict[str, Any]:
    """A throwaway conversion; full depth converts twice for equal bytes."""
    if depth != "full":
        return _check("convert", True, "quick: imports only, no conversion run")
    try:
        markitdown = importlib.import_module("markitdown")
        with tempfile.TemporaryDirectory(prefix="markitdown-doctor-") as folder:
            src = Path(folder) / "doctor.txt"
            src.write_text("# Doctor\n\n- check\n", encoding="utf-8")
            first = str(markitdown.MarkItDown().convert(str(src)).text_content)
            second = str(markitdown.MarkItDown().convert(str(src)).text_content)
            if first != second:
                return _check("convert", False, "same input converted to different bytes", PULL_FIX)
            if _check_structure(first):
                return _check(
                    "convert",
                    False,
                    f"throwaway conversion lost structure: {first!r}",
                    PULL_FIX,
                )
    except Exception as exc:
        return _check("convert", False, f"throwaway conversion failed: {exc}", PULL_FIX)
    return _check("convert", True, "throwaway conversion ok (full: twice, byte-equal)")


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    """Check the converter imports and a throwaway conversion."""
    return {"checks": [_doctor_imports(req.depth), _doctor_convert(req.depth)]}


runner.main()
