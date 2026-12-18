"""PDF validation, PyMuPDF text extraction, scanned-PDF detection, and chunking."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

import pymupdf


MIN_MEANINGFUL_CHARS = 30
DEFAULT_CHUNK_SIZE = 900
DEFAULT_CHUNK_OVERLAP = 150


class PDFProcessingError(Exception):
    """Raised when an uploaded file is not a valid or readable PDF."""


@dataclass
class PageText:
    page_number: int
    text: str


@dataclass
class TextChunk:
    chunk_index: int
    page_number: int
    chunk_text: str


@dataclass
class PDFExtractionResult:
    page_count: int
    pages: list[PageText]
    full_text: str
    chunks: list[TextChunk]
    ocr_required: bool
    has_images: bool
    sha256: str


def compute_sha256(data: bytes) -> str:
    """Return hex SHA-256 checksum for integrity verification."""
    return hashlib.sha256(data).hexdigest()


def validate_pdf_bytes(pdf_bytes: bytes, max_size_bytes: int | None = None) -> None:
    """Validate non-empty PDF signature and optional size limit."""
    if not pdf_bytes:
        raise PDFProcessingError("Uploaded file is empty.")
    if max_size_bytes is not None and len(pdf_bytes) > max_size_bytes:
        max_mb = max_size_bytes / (1024 * 1024)
        raise PDFProcessingError(f"File exceeds the maximum allowed size of {max_mb:.0f} MB.")
    if not pdf_bytes[:1024].lstrip().startswith(b"%PDF-"):
        raise PDFProcessingError("Invalid file format. Only valid PDF files are accepted.")


def _normalize_whitespace(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def build_chunks(
    pages: list[PageText],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[TextChunk]:
    """Split extracted page text into overlapping chunks preserving page numbers."""
    chunks: list[TextChunk] = []
    chunk_idx = 0

    for page in pages:
        text = page.text.strip()
        if not text:
            continue

        if len(text) <= chunk_size:
            chunks.append(
                TextChunk(
                    chunk_index=chunk_idx,
                    page_number=page.page_number,
                    chunk_text=text,
                )
            )
            chunk_idx += 1
            continue

        start = 0
        step = max(100, chunk_size - overlap)
        while start < len(text):
            end = min(len(text), start + chunk_size)
            if end < len(text):
                # Prefer breaking at a sentence or word boundary when possible
                boundary = max(text.rfind(". ", start + 200, end), text.rfind(" ", start + 200, end))
                if boundary > start:
                    end = boundary + 1
            segment = text[start:end].strip()
            if segment:
                chunks.append(
                    TextChunk(
                        chunk_index=chunk_idx,
                        page_number=page.page_number,
                        chunk_text=segment,
                    )
                )
                chunk_idx += 1
            if end >= len(text):
                break
            start = max(start + step, end - overlap)

    return chunks


def extract_pdf_content(pdf_bytes: bytes, max_size_bytes: int | None = None) -> PDFExtractionResult:
    """Extract text, page count, scanned-PDF status, and chunks from PDF bytes."""
    validate_pdf_bytes(pdf_bytes, max_size_bytes=max_size_bytes)
    checksum = compute_sha256(pdf_bytes)

    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise PDFProcessingError(f"Could not open PDF document: {exc}") from exc

    try:
        if doc.is_encrypted:
            raise PDFProcessingError(
                "Password-protected or encrypted PDFs cannot be processed automatically. "
                "Please upload an unlocked PDF."
            )

        page_count = doc.page_count
        if page_count == 0:
            raise PDFProcessingError("The uploaded PDF contains zero pages.")

        pages: list[PageText] = []
        has_images = False

        for idx in range(page_count):
            page = doc.load_page(idx)
            raw_text = page.get_text("text") or ""
            clean_text = _normalize_whitespace(raw_text)
            if page.get_images(full=False):
                has_images = True
            pages.append(PageText(page_number=idx + 1, text=clean_text))

        full_text = "\n\n".join(
            f"[Page {p.page_number}]\n{p.text}" for p in pages if p.text
        ).strip()

        meaningful_chars = len(re.sub(r"\s+", "", "".join(p.text for p in pages)))
        ocr_required = meaningful_chars < MIN_MEANINGFUL_CHARS

        chunks = [] if ocr_required else build_chunks(pages)

        return PDFExtractionResult(
            page_count=page_count,
            pages=pages,
            full_text=full_text,
            chunks=chunks,
            ocr_required=ocr_required,
            has_images=has_images,
            sha256=checksum,
        )
    finally:
        doc.close()
