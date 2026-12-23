"""Stdlib-only structural checks for Docling Markdown and JSON outputs.

Verification never loads Docling or PyTorch: it inspects the exported
``<name>.md`` and ``<name>.json`` files directly to confirm that document
hierarchy (headings / section headers + body children) and table structure
(uniform GFM tables or bounded Docling ``TableItem`` grids) survived.
"""

from __future__ import annotations

import json
import re
from typing import Any

#: A Markdown heading line: 1-6 hashes, whitespace, then non-whitespace text.
HEADING_RE = re.compile(r"^#{1,6}\s+\S", re.MULTILINE)
#: A Markdown pipe-table row: starts and ends with a pipe.
PIPE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
#: A GFM separator cell: optional alignment colons around at least three dashes.
SEPARATOR_CELL_RE = re.compile(r"^:?-{3,}:?$")
#: Text item labels in Docling JSON that mark document hierarchy.
HEADING_LABELS = frozenset({"title", "section_header"})
#: Minimum dimensions and populated cells for a meaningful table.
MIN_GFM_LINES = 3
MIN_TABLE_COLS = 2
MIN_TABLE_ROWS = 2
MIN_NONEMPTY_CELLS = 2


def _strip_fenced_code(text: str) -> str:
    """Return Markdown lines outside fenced ``` or ~~~ code blocks."""
    kept: list[str] = []
    fence: str | None = None
    for line in text.splitlines():
        stripped = line.lstrip()
        marker = stripped[:3]
        if marker in {"```", "~~~"}:
            if fence is None:
                fence = marker
                continue
            if fence == marker:
                fence = None
                continue
        if fence is None:
            kept.append(line)
    return "\n".join(kept)


def _split_pipe_cells(line: str) -> list[str]:
    """Split one GFM table row into stripped cell strings."""
    inner = line.strip()[1:-1]
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", inner)]


def _is_valid_gfm_table(block: list[str]) -> bool:
    """Return whether a contiguous block of pipe lines is a valid GFM table."""
    if len(block) < MIN_GFM_LINES:
        return False
    header = _split_pipe_cells(block[0])
    num_cols = len(header)
    if num_cols < MIN_TABLE_COLS:
        return False
    separator = _split_pipe_cells(block[1])
    if len(separator) != num_cols or not all(SEPARATOR_CELL_RE.fullmatch(c) for c in separator):
        return False
    has_nonempty_data = False
    for row_line in block[2:]:
        cells = _split_pipe_cells(row_line)
        if len(cells) != num_cols:
            return False
        if any(cells):
            has_nonempty_data = True
    return has_nonempty_data


def _pipe_blocks(lines: list[str]) -> list[list[str]]:
    """Group contiguous Markdown pipe-table lines into candidate blocks."""
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if PIPE_ROW_RE.match(line):
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks


def check_markdown(text: str) -> tuple[dict[str, Any], list[str]]:
    """Check Markdown output for heading hierarchy and valid GFM tables.

    Requires at least one ``#`` heading, at least one valid GFM table
    (header + ``|---|`` separator + >=1 data row, >=2 uniform columns),
    and zero malformed GFM tables.
    """
    unwrapped = _strip_fenced_code(text)
    headings = HEADING_RE.findall(unwrapped)
    blocks = _pipe_blocks(unwrapped.splitlines())
    valid_tables = 0
    bad_tables = 0
    for block in blocks:
        if _is_valid_gfm_table(block):
            valid_tables += 1
        else:
            bad_tables += 1
    metrics = {
        "chars": len(text),
        "lines": len(text.splitlines()),
        "headings": len(headings),
        "tables": valid_tables,
        "bad_tables": bad_tables,
    }
    problems: list[str] = []
    if not headings:
        problems.append("no '# ' heading found: document hierarchy was not preserved")
    if valid_tables < 1:
        problems.append(
            "no valid GFM table found (requires header, '|---|' separator, >=1 row, >=2 cols)"
        )
    if bad_tables > 0:
        problems.append(f"found {bad_tables} malformed GFM table(s)")
    return metrics, problems


def _is_int(value: Any) -> bool:
    """Return True for plain integers, excluding booleans."""
    return isinstance(value, int) and not isinstance(value, bool)


def _cell_in_bounds(cell: Any, num_rows: int, num_cols: int) -> tuple[bool, bool]:
    """Return ``(in_bounds, non_empty)`` for one Docling ``TableCell`` dict."""
    if not isinstance(cell, dict):
        return False, False
    sr = cell.get("start_row_offset_idx")
    er = cell.get("end_row_offset_idx")
    sc = cell.get("start_col_offset_idx")
    ec = cell.get("end_col_offset_idx")
    if not (_is_int(sr) and _is_int(er) and _is_int(sc) and _is_int(ec)):
        return False, False
    in_bounds = 0 <= sr < er <= num_rows and 0 <= sc < ec <= num_cols
    non_empty = isinstance(cell.get("text"), str) and bool(cell["text"].strip())
    return in_bounds, non_empty


def _inspect_json_table(table: Any) -> tuple[bool, int, int]:
    """Validate one Docling table entry.

    Returns ``(is_valid, valid_nonempty_cells, out_of_bounds_cells)``.
    """
    if not isinstance(table, dict):
        return False, 0, 0
    data = table.get("data") if isinstance(table.get("data"), dict) else table
    num_rows = data.get("num_rows")
    num_cols = data.get("num_cols")
    cells = data.get("table_cells")
    if not (_is_int(num_rows) and _is_int(num_cols) and isinstance(cells, list)):
        return False, 0, 0
    if num_rows < MIN_TABLE_ROWS or num_cols < MIN_TABLE_COLS:
        return False, 0, 0
    nonempty_in_bounds = 0
    out_of_bounds = 0
    for cell in cells:
        in_bounds, non_empty = _cell_in_bounds(cell, num_rows, num_cols)
        if not in_bounds:
            out_of_bounds += 1
        elif non_empty:
            nonempty_in_bounds += 1
    is_valid = out_of_bounds == 0 and nonempty_in_bounds >= MIN_NONEMPTY_CELLS
    return is_valid, nonempty_in_bounds, out_of_bounds


def _count_json_headings(texts: Any) -> int:
    """Count title and section_header items with non-empty text."""
    if not isinstance(texts, list):
        return 0
    count = 0
    for item in texts:
        if not isinstance(item, dict):
            continue
        if (
            item.get("label") in HEADING_LABELS
            and isinstance(item.get("text"), str)
            and bool(item["text"].strip())
        ):
            count += 1
    return count


def _count_body_children(body: Any) -> int:
    """Return the number of direct children attached to Docling ``body``."""
    if not isinstance(body, dict):
        return 0
    children = body.get("children")
    return len(children) if isinstance(children, list) else 0


def check_json(raw: str) -> tuple[dict[str, Any], list[str]]:
    """Check Docling ``export_to_dict()`` JSON for hierarchy and bounded tables."""
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        metrics = {
            "chars": len(raw),
            "headings": 0,
            "body_children": 0,
            "tables": 0,
            "bad_tables": 0,
            "table_cells": 0,
        }
        return metrics, [f"invalid JSON: {exc}"]
    if not isinstance(doc, dict):
        metrics = {
            "chars": len(raw),
            "headings": 0,
            "body_children": 0,
            "tables": 0,
            "bad_tables": 0,
            "table_cells": 0,
        }
        return metrics, ["Docling JSON root must be an object"]
    headings = _count_json_headings(doc.get("texts"))
    body_children = _count_body_children(doc.get("body"))
    tables_raw = doc.get("tables")
    valid_tables = 0
    bad_tables = 0
    total_cells = 0
    out_of_bounds_total = 0
    if isinstance(tables_raw, list):
        for entry in tables_raw:
            is_valid, cells_ok, oob = _inspect_json_table(entry)
            total_cells += cells_ok
            out_of_bounds_total += oob
            if is_valid:
                valid_tables += 1
            else:
                bad_tables += 1
    metrics = {
        "chars": len(raw),
        "headings": headings,
        "body_children": body_children,
        "tables": valid_tables,
        "bad_tables": bad_tables,
        "table_cells": total_cells,
    }
    problems: list[str] = []
    if headings < 1:
        problems.append("no title or section_header found in Docling JSON texts")
    if body_children < 1:
        problems.append("Docling JSON body.children is empty")
    if valid_tables < 1:
        problems.append("no valid table (>=2 cols, >=2 rows, >=2 non-empty cells in bounds)")
    if out_of_bounds_total > 0:
        problems.append(f"found {out_of_bounds_total} out-of-bounds table cell(s)")
    return metrics, problems
