"""Markdown passthrough parser."""
from __future__ import annotations

from .base import ParseError, ParsedDocument


class MarkdownParser:
    extensions = (".md",)
    name = "markdown"
    version = "1"

    def parse(self, filename: str, content: bytes) -> ParsedDocument:
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ParseError("Markdown 文件必须使用 UTF-8 编码", "RAG_FILE_ENCODING_INVALID") from exc
        if not text.strip():
            raise ParseError("文档正文为空", "RAG_PARSE_EMPTY")
        title = filename.rsplit(".", 1)[0]
        return ParsedDocument(
            markdown=text,
            title=title,
            source_type="markdown",
            source_filename=filename,
            parser_name=self.name,
            parser_version=self.version,
        )
