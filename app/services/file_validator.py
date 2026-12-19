"""Multi-format file validation and lightweight text extraction for non-PDF documents."""

from __future__ import annotations

import os
import re
import zipfile
from io import BytesIO
from xml.etree import ElementTree as ET

from app.config import SUPPORTED_FILE_FORMATS
from app.services.pdf_processor import DEFAULT_CHUNK_OVERLAP, DEFAULT_CHUNK_SIZE, PageText, TextChunk, build_chunks


class FileValidationError(Exception):
    """Raised when an uploaded file has an unsupported format, bad signature, or exceeds size."""


_ZIP_OFFICE_EXTS = {".docx", ".xlsx", ".pptx"}
_OLE_HEADER = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_HEADERS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
_JPEG_HEADER = b"\xff\xd8\xff"
_PNG_HEADER = b"\x89PNG\r\n\x1a\n"


def get_extension(filename: str) -> str:
    """Return lowercased file extension including leading dot."""
    return os.path.splitext((filename or "").strip())[1].lower()


def get_mime_and_label(filename: str, fallback_mime: str | None = None) -> tuple[str, str]:
    """Return (mime_type, human_label) for a filename."""
    ext = get_extension(filename)
    if ext in SUPPORTED_FILE_FORMATS:
        return SUPPORTED_FILE_FORMATS[ext]
    if fallback_mime:
        return fallback_mime, ext.lstrip(".").upper() or "Document"
    return "application/octet-stream", "Document"


def validate_uploaded_file(
    filename: str,
    file_bytes: bytes,
    max_size_bytes: int | None = None,
) -> tuple[str, str, str]:
    """Validate extension, size, and magic-byte signature.

    Returns (ext, mime_type, file_type_label).
    """
    ext = get_extension(filename)
    if ext not in SUPPORTED_FILE_FORMATS:
        allowed = ", ".join(sorted(e.lstrip(".").upper() for e in SUPPORTED_FILE_FORMATS))
        raise FileValidationError(f"Unsupported file type. Allowed formats: {allowed}.")

    if not file_bytes:
        raise FileValidationError("Uploaded file is empty.")

    if max_size_bytes is not None and len(file_bytes) > max_size_bytes:
        max_mb = max_size_bytes / (1024 * 1024)
        raise FileValidationError(f"File exceeds the maximum allowed size of {max_mb:.0f} MB.")

    mime_type, label = SUPPORTED_FILE_FORMATS[ext]

    if ext == ".pdf":
        if not file_bytes[:1024].lstrip().startswith(b"%PDF-"):
            raise FileValidationError("Invalid PDF file signature.")
    elif ext in _ZIP_OFFICE_EXTS:
        if not file_bytes.startswith(_ZIP_HEADERS):
            raise FileValidationError(f"Invalid {label} file signature.")
    elif ext == ".xls":
        if not file_bytes.startswith(_OLE_HEADER):
            raise FileValidationError("Invalid XLS file signature.")
    elif ext in (".jpg", ".jpeg"):
        if not file_bytes.startswith(_JPEG_HEADER):
            raise FileValidationError("Invalid JPEG image file signature.")
    elif ext == ".png":
        if not file_bytes.startswith(_PNG_HEADER):
            raise FileValidationError("Invalid PNG image file signature.")
    elif ext == ".txt":
        if b"\x00" in file_bytes[:2048]:
            raise FileValidationError("Invalid plain text file (binary data detected).")

    return ext, mime_type, label


def _extract_xml_text(xml_bytes: bytes) -> str:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return ""
    texts = [el.text.strip() for el in root.iter() if el.text and el.text.strip()]
    return re.sub(r"[ \t]+", " ", " ".join(texts)).strip()


def extract_non_pdf_text(ext: str, file_bytes: bytes) -> tuple[str, list[TextChunk], int]:
    """Extract readable text from TXT, DOCX, XLSX, or PPTX using Python stdlib.

    Returns (full_text, chunks, page_count).
    """
    if ext == ".txt":
        try:
            text = file_bytes.decode("utf-8")
        except UnicodeDecodeError:
            text = file_bytes.decode("latin-1", errors="ignore")
        cleaned = re.sub(r"\n{3,}", "\n\n", text.replace("\r\n", "\n")).strip()
        if not cleaned:
            return "", [], 1
        pages = [PageText(page_number=1, text=cleaned)]
        return cleaned, build_chunks(pages, DEFAULT_CHUNK_SIZE, DEFAULT_CHUNK_OVERLAP), 1

    if ext in _ZIP_OFFICE_EXTS:
        pages: list[PageText] = []
        try:
            with zipfile.ZipFile(BytesIO(file_bytes)) as zf:
                names = zf.namelist()
                if ext == ".docx":
                    xml_targets = [n for n in names if n == "word/document.xml"]
                elif ext == ".pptx":
                    xml_targets = sorted(
                        n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)
                    )
                else:  # .xlsx
                    xml_targets = sorted(
                        n
                        for n in names
                        if n == "xl/sharedStrings.xml" or re.match(r"^xl/worksheets/sheet\d+\.xml$", n)
                    )

                for idx, member in enumerate(xml_targets, start=1):
                    text = _extract_xml_text(zf.read(member))
                    if text:
                        pages.append(PageText(page_number=idx, text=text))
        except zipfile.BadZipFile:
            return "", [], 0

        if not pages:
            return "", [], 0

        full_text = "\n\n".join(f"[Part {p.page_number}]\n{p.text}" for p in pages).strip()
        return full_text, build_chunks(pages, DEFAULT_CHUNK_SIZE, DEFAULT_CHUNK_OVERLAP), len(pages)

    # Binary image / legacy XLS — preserve original file without conversion
    return "", [], 1
