"""The docling package runner: structured PDF extraction to Markdown and JSON.

Written on the runner SDK (``facet_runner_sdk``, copied into every
environment). Four verbs: ``run`` extracts headings and tables from a PDF
with Docling (CPU-first, optional CUDA GPU) and writes ``<name>.md`` and/or
``<name>.json``; ``verify`` checks table fidelity and hierarchy through
``structure.py``; ``preview`` writes ``generic.schema.json`` previews;
``doctor`` checks the Docling/PyTorch imports, CPU/CUDA availability, and
offline pipeline options plus structural verification.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
import json
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import structure
from facet_runner_sdk import Request, Runner

runner = Runner()

#: The one capability this package serves.
CAPABILITY = "docling.extract"
#: The fix every failing package check names.
PULL_FIX = "facet pull docling"
#: Asset base names must match the manifest pattern.
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
#: Allowed output format options.
VALID_FORMATS = ("markdown", "json", "both")
#: Allowed compute device options.
VALID_DEVICES = ("cpu", "cuda", "auto")
#: Preview summaries stay within generic.schema.json's 160-char limit.
SUMMARY_MAX = 160
#: Imports verified by doctor, paired with their PyPI distribution names.
DOCTOR_IMPORTS = (
    ("docling", "docling"),
    ("docling_core", "docling-core"),
    ("docling_parse", "docling-parse"),
    ("pypdfium2", "pypdfium2"),
    ("torch", "torch"),
    ("pydantic", "pydantic"),
)


def _manifest() -> dict[str, Any]:
    """Return the parsed package.toml manifest."""
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _tool() -> dict[str, str]:
    """Return the tool name and version declared in package.toml."""
    manifest = _manifest()
    return {"name": str(manifest["tool_name"]), "version": str(manifest["version"])}


def _str_input(inputs: dict[str, Any], key: str, default: str = "") -> str:
    """Return a string input or default when omitted/None, rejecting other types."""
    value = inputs.get(key, default)
    if value is None:
        return default
    if not isinstance(value, str):
        raise ValueError(f"{key} {value!r}: expected a string")
    return value


def _params(inputs: dict[str, Any]) -> dict[str, Any]:
    """Normalize and validate extract capability inputs."""
    fmt = _str_input(inputs, "format", "both").strip().lower() or "both"
    if fmt not in VALID_FORMATS:
        raise ValueError(f"format {fmt!r}: expected one of {', '.join(VALID_FORMATS)}")
    device = _str_input(inputs, "device", "cpu").strip().lower() or "cpu"
    if device not in VALID_DEVICES:
        raise ValueError(f"device {device!r}: expected one of {', '.join(VALID_DEVICES)}")
    ocr = inputs.get("ocr", False)
    if not isinstance(ocr, bool):
        raise ValueError(f"ocr {ocr!r}: expected a boolean")
    return {
        "source": _str_input(inputs, "source"),
        "name": _str_input(inputs, "name"),
        "format": fmt,
        "device": device,
        "ocr": ocr,
    }


def _checked_name(raw_name: str) -> str:
    """Validate the asset base name against the manifest regex."""
    name = raw_name.strip()
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"name {name!r}: must match ^[a-z0-9][a-z0-9-]*$")
    return name


def _source_path(raw_source: str, req: Request) -> Path:
    """Resolve and validate the PDF source path relative to piece_dir."""
    raw = raw_source.strip()
    if not raw:
        raise ValueError("the piece has no source")
    path = Path(raw)
    if not path.is_absolute():
        path = req.piece_dir / path
    if not path.is_file():
        raise ValueError(f"{path}: no such source")
    if path.suffix.lower() != ".pdf":
        raise ValueError(
            f"{path.name}: docling.extract takes pdf, got {path.suffix or 'no extension'}"
        )
    return path


def _resolve_device(device: str) -> str:
    """Resolve ``cpu``, ``cuda``, or ``auto`` to ``'CPU'`` or ``'CUDA'``."""
    normalized = device.strip().lower()
    if normalized == "cpu":
        return "CPU"
    if normalized not in {"cuda", "auto"}:
        raise ValueError(f"device {device!r}: expected cpu, cuda, or auto")
    torch = importlib.import_module("torch")
    cuda_ok = bool(torch.cuda.is_available())
    if normalized == "cuda":
        if not cuda_ok:
            raise ValueError("device 'cuda' requested, but CUDA is not available")
        return "CUDA"
    return "CUDA" if cuda_ok else "CPU"


def _convert(src: Path, *, device: str, ocr: bool) -> tuple[str, dict[str, Any]]:
    """Convert one PDF with Docling using lazy SDK imports."""
    accel_mod = importlib.import_module("docling.datamodel.accelerator_options")
    base_mod = importlib.import_module("docling.datamodel.base_models")
    pipeline_mod = importlib.import_module("docling.datamodel.pipeline_options")
    converter_mod = importlib.import_module("docling.document_converter")

    accel_device = getattr(accel_mod.AcceleratorDevice, device)
    accelerator_options = accel_mod.AcceleratorOptions(device=accel_device)
    pipeline_options = pipeline_mod.PdfPipelineOptions(
        do_ocr=ocr,
        do_table_structure=True,
        accelerator_options=accelerator_options,
    )
    format_options = {
        base_mod.InputFormat.PDF: converter_mod.PdfFormatOption(pipeline_options=pipeline_options)
    }
    converter = converter_mod.DocumentConverter(format_options=format_options)
    result = converter.convert(str(src))
    doc = result.document
    return str(doc.export_to_markdown()), dict(doc.export_to_dict())


def _asset_record(
    *,
    filename: str,
    mime: str,
    name: str,
    properties: dict[str, Any],
    params: dict[str, Any],
    source: Path,
) -> dict[str, Any]:
    """Build one runner protocol asset entry."""
    return {
        "file": filename,
        "name": name,
        "kind": "text",
        "mime": mime,
        "properties": properties,
        "params": params,
        "seed": None,
        "inputs": [str(source)],
    }


def _write_markdown(
    req: Request,
    *,
    name: str,
    markdown: str,
    resolved_device: str,
    params: dict[str, Any],
    source: Path,
) -> dict[str, Any]:
    """Write ``<name>.md`` and return its asset record."""
    filename = f"{name}.md"
    (req.out_dir / filename).write_text(markdown, encoding="utf-8")
    md_metrics, _ = structure.check_markdown(markdown)
    properties = {
        "license": "MIT",
        "device": resolved_device.lower(),
        "ocr": params["ocr"],
        "headings": md_metrics["headings"],
        "tables": md_metrics["tables"],
        "chars": md_metrics["chars"],
    }
    return _asset_record(
        filename=filename,
        mime="text/markdown",
        name=name,
        properties=properties,
        params=params,
        source=source,
    )


def _write_json(
    req: Request,
    *,
    name: str,
    doc_dict: dict[str, Any],
    resolved_device: str,
    params: dict[str, Any],
    source: Path,
) -> dict[str, Any]:
    """Write ``<name>.json`` and return its asset record."""
    filename = f"{name}.json"
    raw = json.dumps(doc_dict, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    (req.out_dir / filename).write_text(raw, encoding="utf-8")
    json_metrics, _ = structure.check_json(raw)
    properties = {
        "license": "MIT",
        "device": resolved_device.lower(),
        "ocr": params["ocr"],
        "headings": json_metrics["headings"],
        "tables": json_metrics["tables"],
        "table_cells": json_metrics["table_cells"],
    }
    return _asset_record(
        filename=filename,
        mime="application/json",
        name=name,
        properties=properties,
        params=params,
        source=source,
    )


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    """Extract PDF structure and tables to Markdown and/or JSON."""
    if req.capability != CAPABILITY:
        raise ValueError(f"unknown capability: {req.capability}")
    params = _params(dict(req.inputs))
    name = _checked_name(params["name"])
    source = _source_path(params["source"], req)
    resolved_device = _resolve_device(params["device"])
    markdown, doc_dict = _convert(source, device=resolved_device, ocr=params["ocr"])
    req.out_dir.mkdir(parents=True, exist_ok=True)
    assets: list[dict[str, Any]] = []
    if params["format"] in {"markdown", "both"}:
        assets.append(
            _write_markdown(
                req,
                name=name,
                markdown=markdown,
                resolved_device=resolved_device,
                params=params,
                source=source,
            )
        )
    if params["format"] in {"json", "both"}:
        assets.append(
            _write_json(
                req,
                name=name,
                doc_dict=doc_dict,
                resolved_device=resolved_device,
                params=params,
                source=source,
            )
        )
    return {"tool": _tool(), "assets": assets}


def _verify_one(path: Path) -> dict[str, Any]:
    """Verify one Markdown or JSON output via ``structure.py``."""
    suffix = path.suffix.lower()
    if suffix == ".md":
        thresholds: dict[str, Any] = {"min_headings": 1, "min_tables": 1, "bad_tables": 0}
        checker = structure.check_markdown
    elif suffix == ".json":
        thresholds = {
            "min_headings": 1,
            "min_body_children": 1,
            "min_tables": 1,
            "min_table_cells": 2,
        }
        checker = structure.check_json
    else:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": f"unsupported asset suffix: {suffix or 'none'}"},
            "thresholds": {},
            "verifier": "docling",
        }
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": thresholds,
            "verifier": "docling",
        }
    metrics, problems = checker(raw)
    if problems:
        metrics["reason"] = "; ".join(problems)
    return {
        "file": path.name,
        "passed": not problems,
        "metrics": metrics,
        "thresholds": thresholds,
        "verifier": "docling",
    }


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    """Verify table fidelity and document hierarchy of extracted assets."""
    if req.capability != CAPABILITY:
        raise ValueError(f"unknown capability: {req.capability}")
    return {"assets": [_verify_one(Path(path)) for path in req.assets]}


def _preview_data(path: Path) -> dict[str, Any]:
    """Build a ``generic.schema.json`` preview payload for one asset."""
    raw = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    if suffix == ".json":
        metrics, _ = structure.check_json(raw)
        summary = (
            f"{path.name} · {metrics['headings']} headings · "
            f"{metrics['tables']} tables · {metrics['table_cells']} cells"
        )
        fields: dict[str, int | str] = {
            "format": "json",
            "chars": int(metrics["chars"]),
            "headings": int(metrics["headings"]),
            "body_children": int(metrics["body_children"]),
            "tables": int(metrics["tables"]),
            "bad_tables": int(metrics["bad_tables"]),
            "table_cells": int(metrics["table_cells"]),
        }
    else:
        metrics, _ = structure.check_markdown(raw)
        summary = (
            f"{path.name} · {metrics['headings']} headings · "
            f"{metrics['tables']} tables · {metrics['chars']} chars"
        )
        fields = {
            "format": "markdown",
            "chars": int(metrics["chars"]),
            "lines": int(metrics["lines"]),
            "headings": int(metrics["headings"]),
            "tables": int(metrics["tables"]),
            "bad_tables": int(metrics["bad_tables"]),
        }
    return {
        "preview": 1,
        "kind": "text",
        "summary": summary[:SUMMARY_MAX],
        "fields": fields,
    }


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    """Write ``<asset>.preview.json`` matching ``generic.schema.json``."""
    if req.capability != CAPABILITY:
        raise ValueError(f"unknown capability: {req.capability}")
    req.out_dir.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    for asset in req.assets:
        path = Path(asset)
        preview_name = f"{path.name}.preview.json"
        data = _preview_data(path)
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
        entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """Build one doctor check record."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _version(distribution: str) -> str:
    """Return the installed distribution version or ``'unknown'``."""
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _doctor_imports(depth: str) -> dict[str, Any]:
    """Check the Docling and PyTorch imports at ``quick`` or ``full`` depth."""
    found: list[str] = []
    broken: list[str] = []
    for module_name, distribution in DOCTOR_IMPORTS:
        try:
            if depth == "full":
                importlib.import_module(module_name)
            elif importlib.util.find_spec(module_name) is None:
                raise ModuleNotFoundError(f"No module named {module_name!r}")
            found.append(f"{module_name} {_version(distribution)}")
        except Exception as exc:
            broken.append(f"{module_name}: {exc}")
    detail = "; ".join(broken) if broken else ", ".join(found)
    return _check("imports", not broken, detail, PULL_FIX)


def _doctor_device(depth: str) -> dict[str, Any]:
    """Check CPU default device resolution and probe CUDA availability."""
    try:
        cpu_resolved = _resolve_device("cpu")
        if depth != "full":
            if importlib.util.find_spec("torch") is None:
                return _check("device", False, "torch is missing for CUDA probe", PULL_FIX)
            return _check(
                "device",
                True,
                f"default {cpu_resolved} ready (quick: CUDA probe deferred to full)",
            )
        torch = importlib.import_module("torch")
        cuda_ok = bool(torch.cuda.is_available())
        auto_resolved = _resolve_device("auto")
        status = "CUDA available" if cuda_ok else "CUDA unavailable, CPU fallback active"
        return _check("device", True, f"default {cpu_resolved}, auto->{auto_resolved} ({status})")
    except Exception as exc:
        return _check("device", False, f"device check failed: {exc}", PULL_FIX)


def _doctor_pipeline(depth: str) -> dict[str, Any]:
    """At full depth, instantiate Docling PDF options and run offline structure checks."""
    if depth != "full":
        return _check("pipeline", True, "quick: options and structure checks deferred to full")
    try:
        accel_mod = importlib.import_module("docling.datamodel.accelerator_options")
        base_mod = importlib.import_module("docling.datamodel.base_models")
        pipeline_mod = importlib.import_module("docling.datamodel.pipeline_options")
        converter_mod = importlib.import_module("docling.document_converter")

        opts = pipeline_mod.PdfPipelineOptions(
            do_ocr=False,
            do_table_structure=True,
            accelerator_options=accel_mod.AcceleratorOptions(
                device=accel_mod.AcceleratorDevice.CPU
            ),
        )
        _ = {base_mod.InputFormat.PDF: converter_mod.PdfFormatOption(pipeline_options=opts)}

        sample_md = "# Doctor Report\n\n| Metric | Value |\n| --- | --- |\n| Status | OK |\n"
        _, md_problems = structure.check_markdown(sample_md)
        if md_problems:
            return _check("pipeline", False, f"structure md failed: {md_problems}", PULL_FIX)
        sample_json = json.dumps(
            {
                "texts": [{"label": "section_header", "text": "Doctor Report"}],
                "body": {"children": [{"$ref": "#/texts/0"}]},
                "tables": [
                    {
                        "data": {
                            "num_rows": 2,
                            "num_cols": 2,
                            "table_cells": [
                                {
                                    "text": "Metric",
                                    "start_row_offset_idx": 0,
                                    "end_row_offset_idx": 1,
                                    "start_col_offset_idx": 0,
                                    "end_col_offset_idx": 1,
                                },
                                {
                                    "text": "OK",
                                    "start_row_offset_idx": 1,
                                    "end_row_offset_idx": 2,
                                    "start_col_offset_idx": 1,
                                    "end_col_offset_idx": 2,
                                },
                            ],
                        }
                    }
                ],
            }
        )
        _, json_problems = structure.check_json(sample_json)
        if json_problems:
            return _check("pipeline", False, f"structure json failed: {json_problems}", PULL_FIX)
    except Exception as exc:
        return _check("pipeline", False, f"offline pipeline check failed: {exc}", PULL_FIX)
    return _check("pipeline", True, "offline PdfPipelineOptions + PdfFormatOption and structure ok")


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    """Check imports, CPU/CUDA device resolution, and offline options/structure."""
    return {
        "checks": [
            _doctor_imports(req.depth),
            _doctor_device(req.depth),
            _doctor_pipeline(req.depth),
        ]
    }


runner.main()
