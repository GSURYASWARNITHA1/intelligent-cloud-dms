"""Google Gemini integration for document categorization, summarization, and embeddings."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from google import genai
from google.genai import types

from app.config import AppConfig, DOCUMENT_CATEGORIES


class GeminiServiceError(Exception):
    """Raised when Gemini configuration is missing or an AI API request fails."""


@dataclass
class DocumentAnalysisResult:
    category: str
    summary: str


def _get_client(config: AppConfig) -> genai.Client:
    if not config.gemini_configured:
        raise GeminiServiceError(
            "GEMINI_API_KEY is not configured. Set a valid Google Gemini API key in your .env file."
        )
    return genai.Client(api_key=config.gemini_api_key)


def sanitize_and_trim_for_ai(text: str, max_chars: int = 8000) -> str:
    """Select representative document text and redact high-risk secret patterns before sending to AI."""
    cleaned = (text or "").strip()
    if not cleaned:
        return ""

    # Redact 16-digit card numbers (keep last 4 digits for context)
    cleaned = re.sub(
        r"\b(?:\d[ -]*?){12}(\d{4})\b",
        r"XXXX-XXXX-XXXX-\1",
        cleaned,
    )
    # Redact explicit password/PIN lines
    cleaned = re.sub(
        r"(?i)\b(password|passcode|pin|secret\s*key)\s*[:=]\s*\S+",
        r"\1: [REDACTED]",
        cleaned,
    )

    if len(cleaned) <= max_chars:
        return cleaned

    head_len = int(max_chars * 0.6)
    mid_len = int(max_chars * 0.2)
    tail_len = max_chars - head_len - mid_len

    mid_start = max(head_len, (len(cleaned) // 2) - (mid_len // 2))
    return (
        f"{cleaned[:head_len]}\n\n...[middle excerpt]...\n\n"
        f"{cleaned[mid_start:mid_start + mid_len]}\n\n...[ending excerpt]...\n\n"
        f"{cleaned[-tail_len:]}"
    )


def _normalize_category(raw_category: str) -> str:
    candidate = (raw_category or "").strip()
    for valid in DOCUMENT_CATEGORIES:
        if candidate.lower() == valid.lower():
            return valid
    for valid in DOCUMENT_CATEGORIES:
        if valid.lower() in candidate.lower() or candidate.lower() in valid.lower():
            return valid
    return "Other Documents"


def analyze_document(text: str, filename: str, config: AppConfig) -> DocumentAnalysisResult:
    """Categorize a document and generate a concise summary using Google Gemini."""
    excerpt = sanitize_and_trim_for_ai(text, max_chars=8000)
    if not excerpt:
        raise GeminiServiceError("Cannot analyze an empty document without extracted text.")

    client = _get_client(config)
    categories_bullet = "\n".join(f"- {cat}" for cat in DOCUMENT_CATEGORIES)

    prompt = (
        "You are an enterprise document analysis engine.\n"
        "Analyze the PDF document excerpt below and return ONLY valid JSON with two keys:\n"
        '1. "category": Choose EXACTLY ONE category from this allowed list:\n'
        f"{categories_bullet}\n"
        '2. "summary": Write a clear, concise 2 to 4 sentence summary capturing the document type, '
        "main subject, key figures/dates/organizations if present, and core purpose. "
        "Do not include markdown formatting or bullet points.\n\n"
        f"Filename: {filename}\n\n"
        f"Document Text:\n{excerpt}"
    )

    try:
        response = client.models.generate_content(
            model=config.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.1,
                response_mime_type="application/json",
            ),
        )
        raw_text = (response.text or "").strip()
        if not raw_text:
            raise GeminiServiceError("Gemini returned an empty response during document analysis.")

        parsed = json.loads(raw_text)
        category = _normalize_category(str(parsed.get("category", "")))
        summary = str(parsed.get("summary", "")).strip()
        if not summary:
            raise GeminiServiceError("Gemini response did not include a summary.")
        return DocumentAnalysisResult(category=category, summary=summary)
    except GeminiServiceError:
        raise
    except json.JSONDecodeError as exc:
        raise GeminiServiceError(f"Gemini returned invalid JSON for document analysis: {exc}") from exc
    except Exception as exc:
        raise GeminiServiceError(f"Gemini document analysis failed: {exc}") from exc


def generate_document_embeddings(texts: list[str], config: AppConfig) -> list[list[float]]:
    """Generate vector embeddings for document text chunks in batches."""
    if not texts:
        return []

    client = _get_client(config)
    embeddings: list[list[float]] = []
    batch_size = 20

    try:
        for idx in range(0, len(texts), batch_size):
            batch = texts[idx : idx + batch_size]
            result = client.models.embed_content(
                model=config.gemini_embedding_model,
                contents=batch,
                config=types.EmbedContentConfig(
                    task_type="RETRIEVAL_DOCUMENT",
                    output_dimensionality=config.gemini_embedding_dim,
                ),
            )
            if not result.embeddings or len(result.embeddings) != len(batch):
                raise GeminiServiceError("Gemini embedding count did not match input chunk count.")
            for emb in result.embeddings:
                embeddings.append([float(v) for v in emb.values])
        return embeddings
    except GeminiServiceError:
        raise
    except Exception as exc:
        raise GeminiServiceError(f"Gemini embedding generation failed: {exc}") from exc


def generate_query_embedding(query: str, config: AppConfig) -> list[float]:
    """Generate a query vector embedding for semantic search."""
    cleaned_query = (query or "").strip()
    if not cleaned_query:
        raise GeminiServiceError("Search query cannot be empty.")

    client = _get_client(config)
    try:
        result = client.models.embed_content(
            model=config.gemini_embedding_model,
            contents=cleaned_query,
            config=types.EmbedContentConfig(
                task_type="RETRIEVAL_QUERY",
                output_dimensionality=config.gemini_embedding_dim,
            ),
        )
        if not result.embeddings:
            raise GeminiServiceError("Gemini returned no embedding for search query.")
        return [float(v) for v in result.embeddings[0].values]
    except GeminiServiceError:
        raise
    except Exception as exc:
        raise GeminiServiceError(f"Gemini query embedding failed: {exc}") from exc
