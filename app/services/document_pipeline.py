"""Asynchronous document processing pipeline: PyMuPDF extraction, Gemini AI, and embeddings."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.config import AppConfig
from app.services.file_validator import extract_non_pdf_text, get_extension, get_mime_and_label
from app.services.gemini_service import (
    GeminiServiceError,
    analyze_document,
    generate_document_embeddings,
)
from app.services.pdf_processor import PDFProcessingError, extract_pdf_content
from app.services.supabase_client import get_user_client

_executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="doc-pipeline")


def process_document_pipeline(
    config: AppConfig,
    access_token: str,
    user_id: str,
    document_id: str,
    version_number: int,
    filename: str,
    pdf_bytes: bytes,
    preserve_manual_category: bool = False,
) -> dict[str, Any]:
    """Extract PDF text, detect scanned OCR cases, run Gemini analysis, and store embeddings."""
    client = get_user_client(config, access_token)

    try:
        client.table("documents").update(
            {"processing_status": "processing", "processing_error": None}
        ).eq("id", document_id).eq("user_id", user_id).execute()

        ext = get_extension(filename)
        _, file_label = get_mime_and_label(filename)

        if ext == ".pdf":
            extraction = extract_pdf_content(pdf_bytes, max_size_bytes=config.max_upload_size_bytes)

            if extraction.ocr_required:
                ocr_msg = (
                    "Scanned PDF detected (no selectable text found). "
                    "OCR is required before AI categorization, summarization, and text search can run."
                )
                update_payload = {
                    "page_count": extraction.page_count,
                    "extracted_text": "",
                    "ocr_required": True,
                    "processing_status": "ocr_required",
                    "processing_error": ocr_msg,
                }
                res = (
                    client.table("documents")
                    .update(update_payload)
                    .eq("id", document_id)
                    .eq("user_id", user_id)
                    .execute()
                )
                return (res.data or [update_payload])[0]

            extracted_text = extraction.full_text
            extracted_chunks = extraction.chunks
            page_count = extraction.page_count
        else:
            extracted_text, extracted_chunks, page_count = extract_non_pdf_text(ext, pdf_bytes)
            if not extracted_text:
                note = (
                    f"{file_label} stored in its original format in Supabase Cloud Storage. "
                    "Ready for viewing, downloading, and offline caching."
                )
                update_payload = {
                    "page_count": page_count,
                    "extracted_text": "",
                    "ocr_required": False,
                    "summary": note,
                    "processing_status": "completed",
                    "processing_error": None,
                }
                res = (
                    client.table("documents")
                    .update(update_payload)
                    .eq("id", document_id)
                    .eq("user_id", user_id)
                    .execute()
                )
                return (res.data or [update_payload])[0]

        # Save extracted text immediately so full-text search works even if AI is rate-limited
        client.table("documents").update(
            {
                "page_count": page_count,
                "extracted_text": extracted_text,
                "ocr_required": False,
            }
        ).eq("id", document_id).eq("user_id", user_id).execute()

        # Run Gemini categorization + summarization
        analysis = analyze_document(extracted_text, filename, config)

        # Generate vector embeddings for all chunks
        chunk_texts = [chunk.chunk_text for chunk in extracted_chunks]
        embeddings = generate_document_embeddings(chunk_texts, config) if chunk_texts else []

        # Replace existing chunks for this document
        client.table("document_chunks").delete().eq("document_id", document_id).eq(
            "user_id", user_id
        ).execute()

        if chunk_texts and embeddings:
            chunk_rows = [
                {
                    "document_id": document_id,
                    "user_id": user_id,
                    "chunk_index": chunk.chunk_index,
                    "page_number": chunk.page_number,
                    "chunk_text": chunk.chunk_text,
                    "embedding": emb,
                }
                for chunk, emb in zip(extracted_chunks, embeddings)
            ]
            # Insert chunks in batches of 50
            for idx in range(0, len(chunk_rows), 50):
                client.table("document_chunks").insert(chunk_rows[idx : idx + 50]).execute()

        doc_update: dict[str, Any] = {
            "ai_predicted_category": analysis.category,
            "summary": analysis.summary,
            "processing_status": "completed",
            "processing_error": None,
        }
        if embeddings:
            doc_update["embedding"] = embeddings[0]
        if not preserve_manual_category:
            doc_update["category"] = analysis.category

        res = (
            client.table("documents")
            .update(doc_update)
            .eq("id", document_id)
            .eq("user_id", user_id)
            .execute()
        )

        # Also update version snapshot metadata
        client.table("document_versions").update(
            {"category": analysis.category, "summary": analysis.summary}
        ).eq("document_id", document_id).eq("version_number", version_number).eq(
            "user_id", user_id
        ).execute()

        return (res.data or [doc_update])[0]

    except (PDFProcessingError, GeminiServiceError) as exc:
        client.table("documents").update(
            {"processing_status": "failed", "processing_error": str(exc)}
        ).eq("id", document_id).eq("user_id", user_id).execute()
        return {"processing_status": "failed", "processing_error": str(exc)}
    except Exception as exc:
        client.table("documents").update(
            {"processing_status": "failed", "processing_error": f"Processing failed: {exc}"}
        ).eq("id", document_id).eq("user_id", user_id).execute()
        return {"processing_status": "failed", "processing_error": str(exc)}


def enqueue_document_processing(
    config: AppConfig,
    access_token: str,
    user_id: str,
    document_id: str,
    version_number: int,
    filename: str,
    pdf_bytes: bytes,
    preserve_manual_category: bool = False,
) -> None:
    """Submit document processing to the background worker pool."""
    _executor.submit(
        process_document_pipeline,
        config,
        access_token,
        user_id,
        document_id,
        version_number,
        filename,
        pdf_bytes,
        preserve_manual_category,
    )
