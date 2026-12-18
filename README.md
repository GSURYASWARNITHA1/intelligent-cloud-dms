# Intelligent Cloud Document Management System

A full-stack Cloud Computing & AI Engineering project built with **Python Flask**, **Supabase (Auth, PostgreSQL, pgvector, Private Storage, RLS)**, **PyMuPDF**, and **Google Gemini API**.

## Features

1. **User Authentication & Multi-User Isolation**: Supabase Auth + PostgreSQL Row Level Security (`auth.uid() = user_id`).
2. **Private Cloud Storage**: Encrypted private Supabase Storage bucket (`documents`) with inline viewing, downloads, file size & upload date tracking.
3. **Automatic AI Categorization**: PyMuPDF extracts PDF text and Gemini classifies documents into 7 categories with manual user override support.
4. **Saved AI Summaries**: Concise Gemini summaries stored in PostgreSQL and displayed on card hover (never calling Gemini repeatedly on hover) and in the AI Summary section.
5. **Full-Text PDF Content Search**: Searches inside extracted PDF text using PostgreSQL `tsvector` + phrase matching with highlighted snippets.
6. **AI Semantic Search**: Chunks PDFs, generates 768-dimension Gemini embeddings, and queries PostgreSQL `pgvector` (`match_document_chunks`) for natural-language questions.
7. **Cloud Backup, Versioning & Recycle Bin Recovery**: Maintains separate immutable cloud backup objects (`backups/`) with SHA-256 checksums, version restore, soft-delete Recycle Bin, and configurable retention policy.

## Quick Setup

1. Create a virtual environment and install dependencies:
   ```bash
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```
2. Create a Supabase project, open **SQL Editor**, and run `sql/supabase_schema.sql`.
3. Copy `.env.example` to `.env` and enter your Supabase & Google Gemini credentials.
4. Run locally:
   ```bash
   python run.py
   ```
5. Open `http://localhost:5000`.
