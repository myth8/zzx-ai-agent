"""Excel .xlsx to Markdown parser."""
from __future__ import annotations

import io

from openpyxl import load_workbook

from app.config import Config

from .base import ParseError, ParsedDocument
from .normalizer import table_to_markdown


class XlsxParser:
    extensions = (".xlsx",)
    name = "openpyxl"
    version = "1"

    def parse(self, filename: str, content: bytes) -> ParsedDocument:
        try:
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        except Exception as exc:
            raise ParseError("Excel 文件损坏或格式无效", "RAG_FILE_CORRUPTED") from exc
        pieces: list[str] = []
        warnings: list[str] = []
        try:
            sheets = workbook.worksheets[:Config.RAG_MAX_XLSX_SHEETS]
            if len(workbook.worksheets) > len(sheets):
                warnings.append("Sheet 数量超过限制，后续 Sheet 已截断")
            for sheet in sheets:
                rows = []
                for row in sheet.iter_rows(values_only=True):
                    rows.append(list(row))
                    if len(rows) >= Config.RAG_MAX_XLSX_ROWS:
                        warnings.append(f"Sheet {sheet.title} 行数超过限制，已截断")
                        break
                table = table_to_markdown(
                    rows,
                    max_rows=Config.RAG_MAX_XLSX_ROWS,
                    max_cols=100,
                )
                if table:
                    pieces.append(f"## Sheet: {sheet.title}\n\n{table}")
            title = filename.rsplit(".", 1)[0]
        finally:
            workbook.close()
        if not pieces:
            raise ParseError("Excel 文档没有可提取的内容", "RAG_PARSE_EMPTY")
        return ParsedDocument(
            markdown="\n\n".join(pieces),
            title=title,
            source_type="xlsx",
            source_filename=filename,
            parser_name=self.name,
            parser_version=self.version,
            warnings=warnings,
        )
