"""Upload validation for PDF/Word/Excel/Markdown imports."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

from app.utils.validation import InputValidationError, validate_markdown_mime_type

SUPPORTED_EXTENSIONS = (".md", ".pdf", ".docx", ".xlsx")

PDF_MIME_TYPES = frozenset({"application/pdf", "application/x-pdf"})
OOXML_MIME_TYPES = frozenset({
    "application/zip",
    "application/octet-stream",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
})
MAX_OOXML_ENTRIES = 2000
MAX_OOXML_UNCOMPRESSED = 200 * 1024 * 1024


def _zip_is_ooxml(content: bytes, folder: str) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_OOXML_ENTRIES:
                return False
            if sum(max(0, info.file_size) for info in infos) > MAX_OOXML_UNCOMPRESSED:
                return False
            names = {info.filename for info in infos}
            return "[Content_Types].xml" in names and any(name.startswith(folder + "/") for name in names)
    except (zipfile.BadZipFile, OSError):
        return False


def validate_import_file(filename: str, mimetype: str | None, content: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise InputValidationError(
            "RAG_FILE_INVALID",
            "仅支持 .md、.pdf、.docx、.xlsx 文件",
            "file",
        )
    mime = str(mimetype or "").split(";", 1)[0].strip().lower()
    if suffix == ".md":
        validate_markdown_mime_type(mime)
        try:
            content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise InputValidationError(
                "RAG_FILE_ENCODING_INVALID", "Markdown 文件必须使用 UTF-8 编码", "file"
            ) from exc
        if not content.strip():
            raise InputValidationError("RAG_FILE_EMPTY", "不能上传空文档", "file")
        return suffix
    if suffix == ".pdf":
        if mime and mime not in PDF_MIME_TYPES:
            raise InputValidationError("RAG_FILE_MIME_INVALID", "PDF MIME 类型无效", "file")
        if not content.startswith(b"%PDF-"):
            raise InputValidationError("RAG_FILE_CORRUPTED", "PDF 文件头无效", "file")
        return suffix
    if mime and mime not in OOXML_MIME_TYPES:
        raise InputValidationError("RAG_FILE_MIME_INVALID", "Office 文件 MIME 类型无效", "file")
    folder = "word" if suffix == ".docx" else "xl"
    if not _zip_is_ooxml(content, folder):
        raise InputValidationError("RAG_FILE_CORRUPTED", "Office 文件结构无效", "file")
    return suffix
