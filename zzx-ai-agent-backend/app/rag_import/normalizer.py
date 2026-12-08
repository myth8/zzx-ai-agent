"""Markdown normalization shared by all import parsers."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from .base import ParsedDocument


def _yaml_scalar(value: object) -> str:
    # JSON strings are valid YAML strings and correctly quote colons/newlines.
    return json.dumps(str(value), ensure_ascii=False)


def normalize_text(markdown: str) -> str:
    text = (markdown or "").replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"


def build_markdown(document: ParsedDocument) -> str:
    """Add source front matter for generated documents, preserving Markdown input."""
    text = normalize_text(document.markdown)
    if document.source_type == "markdown":
        return text
    front_matter = "\n".join([
        "---",
        f"title: {_yaml_scalar(document.title)}",
        f"source_type: {_yaml_scalar(document.source_type)}",
        f"source_filename: {_yaml_scalar(document.source_filename)}",
        f"parser: {_yaml_scalar(document.parser_name)}",
        f"parser_version: {_yaml_scalar(document.parser_version)}",
        f"converted_at: {_yaml_scalar(datetime.now(timezone.utc).isoformat())}",
        "---",
    ])
    return front_matter + "\n\n" + text


def escape_table_cell(value: object) -> str:
    if value is None:
        return ""
    return str(value).replace("|", "\\|").replace("\n", "<br>").strip()


def table_to_markdown(rows: list[list[object]], *, max_rows: int, max_cols: int) -> str:
    """Render a rectangular cell matrix as a Markdown table."""
    rows = [list(row)[:max_cols] for row in rows[:max_rows]]
    rows = [row for row in rows if any(cell not in (None, "") for cell in row)]
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    padded = [row + [""] * (width - len(row)) for row in rows]
    header = [escape_table_cell(cell) for cell in padded[0]]
    separator = ["---"] * width
    body = [[escape_table_cell(cell) for cell in row] for row in padded[1:]]
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join(separator) + " |"]
    lines.extend("| " + " | ".join(row) + " |" for row in body)
    return "\n".join(lines)
