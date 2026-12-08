"""Word .docx to Markdown parser."""
from __future__ import annotations

import io

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.config import Config

from .base import ParseError, ParsedDocument
from .normalizer import table_to_markdown


def _iter_blocks(document):
    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, document)
        elif child.tag == qn("w:tbl"):
            yield Table(child, document)


def _heading_level(paragraph) -> int:
    style = (paragraph.style.name or "").lower() if paragraph.style else ""
    if style.startswith("heading "):
        try:
            return max(1, min(6, int(style.split()[-1])))
        except ValueError:
            pass
    if style == "title":
        return 1
    return 0


class DocxParser:
    extensions = (".docx",)
    name = "python-docx"
    version = "1"

    def parse(self, filename: str, content: bytes) -> ParsedDocument:
        try:
            document = Document(io.BytesIO(content))
        except Exception as exc:
            raise ParseError("Word 文件损坏或格式无效", "RAG_FILE_CORRUPTED") from exc
        pieces: list[str] = []
        warnings: list[str] = []
        paragraph_count = 0
        try:
            for block in _iter_blocks(document):
                if isinstance(block, Paragraph):
                    paragraph_count += 1
                    if paragraph_count > Config.RAG_MAX_DOCX_PARAGRAPHS:
                        warnings.append("段落数量超过限制，后续内容已截断")
                        break
                    text = (block.text or "").strip()
                    if not text:
                        continue
                    level = _heading_level(block)
                    pieces.append(("#" * level + " " + text) if level else text)
                else:
                    rows = []
                    for row in block.rows:
                        rows.append([cell.text for cell in row.cells])
                    table = table_to_markdown(
                        rows,
                        max_rows=Config.RAG_MAX_XLSX_ROWS,
                        max_cols=100,
                    )
                    if table:
                        pieces.append(table)
            images = len(getattr(document, "inline_shapes", []) or [])
            if images:
                warnings.append(f"文档包含 {images} 张图片，当前版本不支持图片解析")
            title = filename.rsplit(".", 1)[0]
        finally:
            # python-docx does not expose a close operation; object is scoped.
            pass
        if not pieces:
            raise ParseError("Word 文档没有可提取的正文", "RAG_PARSE_EMPTY")
        return ParsedDocument(
            markdown="\n\n".join(pieces),
            title=title,
            source_type="docx",
            source_filename=filename,
            parser_name=self.name,
            parser_version=self.version,
            warnings=warnings,
        )
