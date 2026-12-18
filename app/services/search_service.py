"""Full-text content search and pgvector semantic search services."""

from __future__ import annotations

import html
import re
from typing import Any

from supabase import Client

from app.config import AppConfig
from app.services.gemini_service import generate_query_embedding


def build_highlighted_snippets(
    text: str,
    query: str,
    max_snippets: int = 3,
    context_chars: int = 120,
) -> tuple[list[str], int]:
    """Find phrase or term matches inside text and return XSS-safe HTML snippets with <mark>."""
    source = (text or "").strip()
    clean_query = (query or "").strip()
    if not source or not clean_query:
        return [], 0

    # Try exact phrase first; fall back to individual meaningful terms
    phrase_pattern = re.compile(re.escape(clean_query), re.IGNORECASE)
    matches = list(phrase_pattern.finditer(source))

    terms = [t for t in re.split(r"\s+", clean_query) if len(t) >= 2]
    if not matches and terms:
        union_regex = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
        term_pattern = re.compile(union_regex, re.IGNORECASE)
        matches = list(term_pattern.finditer(source))
        highlight_pattern = term_pattern
    else:
        highlight_pattern = phrase_pattern

    if not matches:
        return [], 0

    snippets: list[str] = []
    used_ranges: list[tuple[int, int]] = []

    for match in matches:
        if len(snippets) >= max_snippets:
            break
        start = max(0, match.start() - context_chars)
        end = min(len(source), match.end() + context_chars)

        # Avoid overlapping snippets
        if any(not (end <= u_start or start >= u_end) for u_start, u_end in used_ranges):
            continue
        used_ranges.append((start, end))

        raw_slice = source[start:end]
        rendered = _highlight_escaped(raw_slice, highlight_pattern)
        prefix = "..." if start > 0 else ""
        suffix = "..." if end < len(source) else ""
        snippets.append(f"{prefix}{rendered}{suffix}")

    return snippets, len(matches)


def _highlight_escaped(raw_slice: str, pattern: re.Pattern[str]) -> str:
    """Escape HTML first, then wrap regex matches in <mark> tags safely."""
    parts: list[str] = []
    last_idx = 0
    for m in pattern.finditer(raw_slice):
        parts.append(html.escape(raw_slice[last_idx : m.start()]))
        parts.append(f"<mark>{html.escape(m.group(0))}</mark>")
        last_idx = m.end()
    parts.append(html.escape(raw_slice[last_idx:]))
    return "".join(parts)


def full_text_search(
    client: Client,
    query: str,
    category: str | None = None,
) -> list[dict[str, Any]]:
    """Search document extracted_text, filename, and summary using PostgreSQL queries."""
    clean_query = (query or "").strip()
    if not clean_query:
        return []

    # Sanitize characters that break PostgREST .or_() filter syntax
    safe_filter_q = re.sub(r"[(),]", " ", clean_query).strip()
    safe_filter_q = safe_filter_q.replace("%", "\\%").replace("_", "\\_")

    base_fields = (
        "id, filename, category, summary, extracted_text, file_size, "
        "page_count, current_version, ocr_required, processing_status, created_at"
    )

    seen_docs: dict[str, dict[str, Any]] = {}

    # 1. Exact phrase / substring match across extracted_text, filename, summary
    if safe_filter_q:
        ilike_query = (
            client.table("documents")
            .select(base_fields)
            .eq("is_deleted", False)
            .or_(
                f"extracted_text.ilike.%{safe_filter_q}%,"
                f"filename.ilike.%{safe_filter_q}%,"
                f"summary.ilike.%{safe_filter_q}%"
            )
            .limit(50)
        )
        if category and category != "All":
            ilike_query = ilike_query.eq("category", category)
        res_ilike = ilike_query.execute()
        for row in res_ilike.data or []:
            seen_docs[row["id"]] = row

    # 2. PostgreSQL full-text tsvector search (handles stemming & multi-word queries)
    try:
        fts_query = (
            client.table("documents")
            .select(base_fields)
            .eq("is_deleted", False)
            .text_search("search_vector", clean_query, options={"type": "websearch", "config": "english"})
            .limit(50)
        )
        if category and category != "All":
            fts_query = fts_query.eq("category", category)
        res_fts = fts_query.execute()
        for row in res_fts.data or []:
            seen_docs.setdefault(row["id"], row)
    except Exception:
        # Websearch syntax may fail on unusual punctuation; ilike already covered substring match
        pass

    results: list[dict[str, Any]] = []
    lower_q = clean_query.lower()

    for doc in seen_docs.values():
        extracted_text = doc.get("extracted_text") or ""
        snippets, match_count = build_highlighted_snippets(extracted_text, clean_query)

        # If matched in filename or summary when text didn't have exact snippet
        filename = doc.get("filename") or ""
        summary = doc.get("summary") or ""
        if not snippets and summary:
            sum_snippets, sum_count = build_highlighted_snippets(summary, clean_query, max_snippets=1)
            snippets.extend(sum_snippets)
            match_count += sum_count

        in_filename = lower_q in filename.lower()
        score = (match_count * 10) + (15 if in_filename else 0) + (5 if lower_q in extracted_text.lower() else 0)

        results.append(
            {
                "id": doc["id"],
                "filename": filename,
                "category": doc.get("category", "Other Documents"),
                "summary": summary,
                "file_size": doc.get("file_size", 0),
                "page_count": doc.get("page_count", 0),
                "current_version": doc.get("current_version", 1),
                "created_at": doc.get("created_at"),
                "match_count": max(1, match_count) if (in_filename or snippets) else 0,
                "in_filename": in_filename,
                "snippets": snippets,
                "score": score,
            }
        )

    results.sort(key=lambda item: (item["score"], item.get("created_at") or ""), reverse=True)
    return results


def semantic_search(
    client: Client,
    query: str,
    config: AppConfig,
    threshold: float = 0.28,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Convert natural-language query into an embedding and query pgvector RPC."""
    query_embedding = generate_query_embedding(query, config)

    response = client.rpc(
        "match_document_chunks",
        {
            "query_embedding": query_embedding,
            "match_threshold": threshold,
            "match_count": limit,
        },
    ).execute()

    grouped: dict[str, dict[str, Any]] = {}
    for row in response.data or []:
        doc_id = row["document_id"]
        similarity = float(row.get("similarity", 0.0))
        entry = grouped.get(doc_id)
        excerpt = {
            "page_number": row.get("page_number", 1),
            "text": row.get("chunk_text", ""),
            "similarity_percent": round(similarity * 100, 1),
        }
        if entry is None:
            grouped[doc_id] = {
                "id": doc_id,
                "filename": row.get("filename", "Document.pdf"),
                "category": row.get("category", "Other Documents"),
                "summary": row.get("summary") or "",
                "best_similarity": similarity,
                "similarity_percent": round(similarity * 100, 1),
                "excerpts": [excerpt],
            }
        else:
            if similarity > entry["best_similarity"]:
                entry["best_similarity"] = similarity
                entry["similarity_percent"] = round(similarity * 100, 1)
            if len(entry["excerpts"]) < 2:
                entry["excerpts"].append(excerpt)

    ranked = sorted(grouped.values(), key=lambda x: x["best_similarity"], reverse=True)
    return ranked
