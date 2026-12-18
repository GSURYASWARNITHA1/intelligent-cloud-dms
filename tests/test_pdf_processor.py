"""Tests for PyMuPDF extraction, scanned PDF detection, chunking, and validation."""

from __future__ import annotations

import pymupdf
import pytest

from app.services.pdf_processor import (
    PDFProcessingError,
    compute_sha256,
    extract_pdf_content,
    validate_pdf_bytes,
)


def _make_text_pdf(pages_text: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages_text:
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=12)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def _make_blank_scanned_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page()
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def test_extract_multipage_pdf_and_chunks():
    long_p1 = "Cloud Computing architecture enables scalable document storage. " * 25
    p2 = "College fee payment receipt number 2026-881 for tuition and hostel fees."
    pdf_bytes = _make_text_pdf([long_p1, p2])

    result = extract_pdf_content(pdf_bytes)

    assert result.page_count == 2
    assert result.ocr_required is False
    assert "Cloud Computing architecture" in result.full_text
    assert "College fee payment receipt" in result.full_text
    assert len(result.chunks) >= 2
    assert result.chunks[-1].page_number == 2
    assert result.sha256 == compute_sha256(pdf_bytes)


def test_detects_scanned_pdf_requiring_ocr():
    pdf_bytes = _make_blank_scanned_pdf()
    result = extract_pdf_content(pdf_bytes)

    assert result.page_count == 1
    assert result.ocr_required is True
    assert result.chunks == []
    assert result.full_text == ""


def test_rejects_non_pdf_and_oversized_files():
    with pytest.raises(PDFProcessingError, match="empty"):
        validate_pdf_bytes(b"")

    with pytest.raises(PDFProcessingError, match="Only valid PDF"):
        validate_pdf_bytes(b"Hello plain text file")

    small_pdf = _make_text_pdf(["Hello PDF"])
    with pytest.raises(PDFProcessingError, match="maximum allowed size"):
        validate_pdf_bytes(small_pdf, max_size_bytes=10)
