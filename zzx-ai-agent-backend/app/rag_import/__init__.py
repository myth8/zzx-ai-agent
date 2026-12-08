"""Multi-format to Markdown import parsers.

Parser dependencies are imported lazily so a Markdown-only deployment does not
need PDF/Office libraries at process startup.
"""
from pathlib import Path

from .base import ParseError, ParsedDocument, UnsupportedFileType
from .normalizer import build_markdown
from .validation import validate_import_file


SUPPORTED_EXTENSIONS = (".md", ".pdf", ".docx", ".xlsx")


def _parser_for(suffix: str):
    if suffix == ".md":
        from .markdown_parser import MarkdownParser
        return MarkdownParser()
    if suffix == ".pdf":
        from .pdf_parser import PdfParser
        return PdfParser()
    if suffix == ".docx":
        from .docx_parser import DocxParser
        return DocxParser()
    if suffix == ".xlsx":
        from .xlsx_parser import XlsxParser
        return XlsxParser()
    raise UnsupportedFileType(suffix)


def parse_document(filename: str, content: bytes) -> ParsedDocument:
    suffix = Path(filename).suffix.lower()
    parser = _parser_for(suffix)
    parsed = parser.parse(filename, content)
    parsed.markdown = build_markdown(parsed)
    return parsed


__all__ = [
    "ParseError",
    "ParsedDocument",
    "UnsupportedFileType",
    "SUPPORTED_EXTENSIONS",
    "parse_document",
    "validate_import_file",
]
