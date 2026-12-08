"""PDF to Markdown parser using PyMuPDF.

Images are intentionally not extracted in the first version; the index is
text-only. Scanned PDFs without a text layer are rejected rather than indexed
as empty content.
"""
from __future__ import annotations

from app.config import Config

from .base import ParseError, ParsedDocument


class PdfParser:
    extensions = (".pdf",)
    name = "pymupdf"
    version = "1"

    def parse(self, filename: str, content: bytes) -> ParsedDocument:
        try:
            import pymupdf
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise ParseError("PDF 解析依赖未安装", "RAG_PARSE_FAILED") from exc
        try:
            document = pymupdf.open(stream=content, filetype="pdf")
        except Exception as exc:
            raise ParseError("PDF 文件损坏或格式无效", "RAG_FILE_CORRUPTED") from exc
        if document.needs_pass:
            document.close()
            raise ParseError("暂不支持加密 PDF", "RAG_FILE_CORRUPTED")
        page_limit = Config.RAG_MAX_PDF_PAGES
        if document.page_count > page_limit:
            document.close()
            raise ParseError(f"PDF 页数超过限制（最多 {page_limit} 页）", "RAG_PARSE_LIMIT")
        pieces: list[str] = []
        warnings: list[str] = []
        try:
            for index, page in enumerate(document, start=1):
                text = (page.get_text("text") or "").strip()
                if text:
                    pieces.append(f"<!-- page: {index} -->\n\n{text}")
            title = (document.metadata or {}).get("title") or filename.rsplit(".", 1)[0]
        finally:
            document.close()
        if not pieces:
            raise ParseError("PDF 未识别到文本层，可能需要 OCR", "RAG_PARSE_EMPTY")
        return ParsedDocument(
            markdown="\n\n".join(pieces),
            title=str(title).strip() or filename.rsplit(".", 1)[0],
            source_type="pdf",
            source_filename=filename,
            parser_name=self.name,
            parser_version=self.version,
            warnings=warnings,
            metadata={"page_count": len(pieces)},
        )
