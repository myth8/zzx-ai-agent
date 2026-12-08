"""Common types and helpers for RAG file import parsers."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class ParseError(Exception):
    """A user-correctable parsing failure with a stable API code."""

    def __init__(self, message: str, code: str = "RAG_PARSE_FAILED"):
        super().__init__(message)
        self.code = code


class UnsupportedFileType(ParseError):
    def __init__(self, suffix: str):
        super().__init__(f"不支持的文件类型：{suffix or '未知'}", "RAG_FILE_TYPE_UNSUPPORTED")


@dataclass
class ParsedDocument:
    markdown: str
    title: str
    source_type: str
    source_filename: str
    parser_name: str
    parser_version: str = "1"
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
