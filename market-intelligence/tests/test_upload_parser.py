from __future__ import annotations

import unittest
from io import BytesIO

from pypdf import PdfWriter

from market_intelligence.services.core.upload_parser import (
    extract_upload_text,
    normalize_upload_name,
    validate_upload_type,
)


class UploadParserTests(unittest.TestCase):
    def test_extracts_utf8_text_and_normalizes_client_filename(self):
        self.assertEqual(normalize_upload_name(r"C:\reports\week-1.md"), "week-1.md")
        self.assertEqual(
            extract_upload_text(
                "Quarterback A is questionable.".encode(),
                file_name="week-1.md",
                content_type="text/plain; charset=utf-8",
                max_pages=50,
            ),
            "Quarterback A is questionable.",
        )

    def test_rejects_binary_or_invalid_utf8_text(self):
        for data in (b"bad\x00text", b"\xff"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                extract_upload_text(
                    data,
                    file_name="report.txt",
                    content_type="text/plain",
                    max_pages=50,
                )

    def test_rejects_unsupported_type_and_invalid_pdf(self):
        with self.assertRaises(ValueError):
            validate_upload_type("report.pdf", "text/html")
        with self.assertRaises(ValueError):
            extract_upload_text(
                b"not a pdf",
                file_name="report.pdf",
                content_type="application/pdf",
                max_pages=50,
            )

    def test_enforces_pdf_page_limit(self):
        writer = PdfWriter()
        writer.add_blank_page(width=72, height=72)
        writer.add_blank_page(width=72, height=72)
        buffer = BytesIO()
        writer.write(buffer)

        with self.assertRaisesRegex(ValueError, "page limit"):
            extract_upload_text(
                buffer.getvalue(),
                file_name="report.pdf",
                content_type="application/pdf",
                max_pages=1,
            )
