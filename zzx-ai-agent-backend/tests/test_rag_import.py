"""Tests for PDF/Word/Excel/Markdown import parsers."""
import io
import unittest

from app.rag_import import parse_document, validate_import_file
from app.utils.validation import InputValidationError


def make_docx():
    from docx import Document

    document = Document()
    document.add_heading("Word 标题", level=1)
    document.add_paragraph("这是 Word 正文。")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "名称"
    table.cell(0, 1).text = "数量"
    table.cell(1, 0).text = "苹果"
    table.cell(1, 1).text = "3"
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def make_xlsx():
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "预算"
    sheet.append(["项目", "金额"])
    sheet.append(["交通", 120])
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def make_pdf():
    import pymupdf

    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "PDF body text")
    output = document.tobytes()
    document.close()
    return output


class MarkdownImportTest(unittest.TestCase):
    def test_markdown_is_preserved_and_validated(self):
        parsed = parse_document("guide.md", b"# Title\n\nBody")
        self.assertEqual(parsed.source_type, "markdown")
        self.assertIn("# Title", parsed.markdown)

    def test_empty_markdown_is_rejected(self):
        with self.assertRaises(Exception):
            parse_document("empty.md", b"   ")

    def test_unsupported_extension_is_rejected(self):
        with self.assertRaises(Exception):
            validate_import_file("guide.txt", "text/plain", b"text")


class OfficeImportTest(unittest.TestCase):
    def test_docx_headings_and_tables_convert_to_markdown(self):
        parsed = parse_document("report.docx", make_docx())
        self.assertEqual(parsed.source_type, "docx")
        self.assertIn("# Word 标题", parsed.markdown)
        self.assertIn("| 名称 | 数量 |", parsed.markdown)
        self.assertIn("苹果", parsed.markdown)

    def test_xlsx_sheets_convert_to_markdown(self):
        parsed = parse_document("budget.xlsx", make_xlsx())
        self.assertEqual(parsed.source_type, "xlsx")
        self.assertIn("## Sheet: 预算", parsed.markdown)
        self.assertIn("| 项目 | 金额 |", parsed.markdown)
        self.assertIn("交通", parsed.markdown)

    def test_pdf_text_converts_to_markdown(self):
        parsed = parse_document("report.pdf", make_pdf())
        self.assertEqual(parsed.source_type, "pdf")
        self.assertIn("PDF body text", parsed.markdown)
        self.assertIn("<!-- page: 1 -->", parsed.markdown)

    def test_pdf_corrupted_is_rejected(self):
        with self.assertRaises(Exception):
            parse_document("broken.pdf", b"not a pdf")

    def test_ooxml_magic_is_validated(self):
        with self.assertRaises(InputValidationError):
            validate_import_file(
                "broken.docx",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                b"not a zip",
            )


if __name__ == "__main__":
    unittest.main()
