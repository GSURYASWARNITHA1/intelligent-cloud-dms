-- ==============================================================================
-- Intelligent Cloud Document Management System - Supabase PostgreSQL Schema
-- ==============================================================================
-- Run this entire script in the Supabase SQL Editor (Dashboard -> SQL Editor).

-- 1. Enable required extensions
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;

-- 2. Updated-at helper trigger
CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$;

-- 3. User Settings & Quota / Retention Policy table
CREATE TABLE IF NOT EXISTS public.user_settings (
    user_id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    full_name text DEFAULT '',
    retention_days integer NOT NULL DEFAULT 30 CHECK (retention_days BETWEEN 1 AND 365),
    auto_backup boolean NOT NULL DEFAULT true,
    storage_quota_bytes bigint NOT NULL DEFAULT 524288000,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

DROP TRIGGER IF EXISTS trg_user_settings_updated_at ON public.user_settings;
CREATE TRIGGER trg_user_settings_updated_at
    BEFORE UPDATE ON public.user_settings
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- 4. Documents table
CREATE TABLE IF NOT EXISTS public.documents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    filename text NOT NULL,
    storage_path text NOT NULL,
    file_size bigint NOT NULL CHECK (file_size >= 0),
    mime_type text NOT NULL DEFAULT 'application/pdf',
    checksum_sha256 text,
    page_count integer NOT NULL DEFAULT 0,
    extracted_text text NOT NULL DEFAULT '',
    ocr_required boolean NOT NULL DEFAULT false,
    processing_status text NOT NULL DEFAULT 'pending'
        CHECK (processing_status IN ('pending', 'processing', 'completed', 'ocr_required', 'failed')),
    processing_error text,
    category text NOT NULL DEFAULT 'Other Documents',
    ai_predicted_category text,
    category_manually_edited boolean NOT NULL DEFAULT false,
    summary text,
    embedding vector(768),
    search_vector tsvector GENERATED ALWAYS AS (
        to_tsvector(
            'english',
            coalesce(filename, '') || ' ' ||
            coalesce(category, '') || ' ' ||
            coalesce(summary, '') || ' ' ||
            coalesce(extracted_text, '')
        )
    ) STORED,
    current_version integer NOT NULL DEFAULT 1,
    is_offline_selected boolean NOT NULL DEFAULT false,
    is_deleted boolean NOT NULL DEFAULT false,
    deleted_at timestamptz,
    purge_after timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

DROP TRIGGER IF EXISTS trg_documents_updated_at ON public.documents;
CREATE TRIGGER trg_documents_updated_at
    BEFORE UPDATE ON public.documents
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- 5. Document Versions & Cloud Backup table
CREATE TABLE IF NOT EXISTS public.document_versions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id uuid NOT NULL REFERENCES public.documents(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    version_number integer NOT NULL,
    filename text NOT NULL,
    storage_path text NOT NULL,
    backup_storage_path text NOT NULL,
    file_size bigint NOT NULL CHECK (file_size >= 0),
    checksum_sha256 text NOT NULL,
    category text,
    summary text,
    change_note text DEFAULT 'Uploaded version',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, version_number)
);

-- 6. Document Chunks for Semantic Search (pgvector)
CREATE TABLE IF NOT EXISTS public.document_chunks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id uuid NOT NULL REFERENCES public.documents(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    chunk_index integer NOT NULL,
    page_number integer NOT NULL DEFAULT 1,
    chunk_text text NOT NULL,
    embedding vector(768) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- 7. Performance & Search Indexes
CREATE INDEX IF NOT EXISTS idx_documents_user_deleted
    ON public.documents (user_id, is_deleted, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_documents_category
    ON public.documents (user_id, category)
    WHERE is_deleted = false;

CREATE INDEX IF NOT EXISTS idx_documents_search_vector
    ON public.documents USING GIN (search_vector);

CREATE INDEX IF NOT EXISTS idx_document_versions_doc
    ON public.document_versions (document_id, version_number DESC);

CREATE INDEX IF NOT EXISTS idx_document_chunks_doc
    ON public.document_chunks (document_id, chunk_index);

CREATE INDEX IF NOT EXISTS idx_document_chunks_embedding
    ON public.document_chunks USING hnsw (embedding vector_cosine_ops);

-- 8. Row Level Security (RLS)
ALTER TABLE public.user_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_chunks ENABLE ROW LEVEL SECURITY;

-- Policies for user_settings
DROP POLICY IF EXISTS "user_settings_select_own" ON public.user_settings;
CREATE POLICY "user_settings_select_own" ON public.user_settings
    FOR SELECT USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "user_settings_insert_own" ON public.user_settings;
CREATE POLICY "user_settings_insert_own" ON public.user_settings
    FOR INSERT WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "user_settings_update_own" ON public.user_settings;
CREATE POLICY "user_settings_update_own" ON public.user_settings
    FOR UPDATE USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "user_settings_delete_own" ON public.user_settings;
CREATE POLICY "user_settings_delete_own" ON public.user_settings
    FOR DELETE USING (auth.uid() = user_id);

-- Policies for documents
DROP POLICY IF EXISTS "documents_select_own" ON public.documents;
CREATE POLICY "documents_select_own" ON public.documents
    FOR SELECT USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "documents_insert_own" ON public.documents;
CREATE POLICY "documents_insert_own" ON public.documents
    FOR INSERT WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "documents_update_own" ON public.documents;
CREATE POLICY "documents_update_own" ON public.documents
    FOR UPDATE USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "documents_delete_own" ON public.documents;
CREATE POLICY "documents_delete_own" ON public.documents
    FOR DELETE USING (auth.uid() = user_id);

-- Policies for document_versions
DROP POLICY IF EXISTS "document_versions_select_own" ON public.document_versions;
CREATE POLICY "document_versions_select_own" ON public.document_versions
    FOR SELECT USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "document_versions_insert_own" ON public.document_versions;
CREATE POLICY "document_versions_insert_own" ON public.document_versions
    FOR INSERT WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "document_versions_update_own" ON public.document_versions;
CREATE POLICY "document_versions_update_own" ON public.document_versions
    FOR UPDATE USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "document_versions_delete_own" ON public.document_versions;
CREATE POLICY "document_versions_delete_own" ON public.document_versions
    FOR DELETE USING (auth.uid() = user_id);

-- Policies for document_chunks
DROP POLICY IF EXISTS "document_chunks_select_own" ON public.document_chunks;
CREATE POLICY "document_chunks_select_own" ON public.document_chunks
    FOR SELECT USING (auth.uid() = user_id);

DROP POLICY IF EXISTS "document_chunks_insert_own" ON public.document_chunks;
CREATE POLICY "document_chunks_insert_own" ON public.document_chunks
    FOR INSERT WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS "document_chunks_delete_own" ON public.document_chunks;
CREATE POLICY "document_chunks_delete_own" ON public.document_chunks
    FOR DELETE USING (auth.uid() = user_id);

-- 9. Semantic Search RPC (SECURITY INVOKER preserves user RLS)
CREATE OR REPLACE FUNCTION public.match_document_chunks(
    query_embedding vector(768),
    match_threshold float DEFAULT 0.30,
    match_count int DEFAULT 20
)
RETURNS TABLE (
    chunk_id uuid,
    document_id uuid,
    filename text,
    category text,
    summary text,
    page_number integer,
    chunk_text text,
    similarity float
)
LANGUAGE sql
STABLE
SECURITY INVOKER
AS $$
    SELECT
        dc.id AS chunk_id,
        d.id AS document_id,
        d.filename,
        d.category,
        d.summary,
        dc.page_number,
        dc.chunk_text,
        1 - (dc.embedding <=> query_embedding) AS similarity
    FROM public.document_chunks dc
    INNER JOIN public.documents d ON d.id = dc.document_id
    WHERE d.is_deleted = false
      AND d.user_id = auth.uid()
      AND dc.user_id = auth.uid()
      AND (1 - (dc.embedding <=> query_embedding)) >= match_threshold
    ORDER BY dc.embedding <=> query_embedding ASC
    LIMIT match_count;
$$;

-- 10. Private Storage Bucket & Storage RLS Policies (Multi-Format Support)
INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES (
    'documents',
    'documents',
    false,
    26214400, -- 25 MB
    ARRAY[
        'application/pdf',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'application/vnd.ms-excel',
        'application/vnd.openxmlformats-officedocument.presentationml.presentation',
        'image/jpeg',
        'image/png',
        'text/plain'
    ]
)
ON CONFLICT (id) DO UPDATE
SET public = false,
    file_size_limit = EXCLUDED.file_size_limit,
    allowed_mime_types = EXCLUDED.allowed_mime_types;

-- 11. Explicit Table & Function Grants for Authenticated Role (RLS enforces row ownership)
GRANT USAGE ON SCHEMA public TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.user_settings TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.documents TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.document_versions TO authenticated;
GRANT SELECT, INSERT, DELETE ON TABLE public.document_chunks TO authenticated;
GRANT EXECUTE ON FUNCTION public.match_document_chunks(vector, float, int) TO authenticated;

-- 12. Migration for existing databases (Cross-Device Offline Selection Sync)
ALTER TABLE public.documents
    ADD COLUMN IF NOT EXISTS is_offline_selected boolean NOT NULL DEFAULT false;

DROP POLICY IF EXISTS "storage_documents_select_own" ON storage.objects;
CREATE POLICY "storage_documents_select_own" ON storage.objects
    FOR SELECT TO authenticated
    USING (
        bucket_id = 'documents'
        AND auth.uid()::text = (storage.foldername(name))[1]
    );

DROP POLICY IF EXISTS "storage_documents_insert_own" ON storage.objects;
CREATE POLICY "storage_documents_insert_own" ON storage.objects
    FOR INSERT TO authenticated
    WITH CHECK (
        bucket_id = 'documents'
        AND auth.uid()::text = (storage.foldername(name))[1]
    );

DROP POLICY IF EXISTS "storage_documents_update_own" ON storage.objects;
CREATE POLICY "storage_documents_update_own" ON storage.objects
    FOR UPDATE TO authenticated
    USING (
        bucket_id = 'documents'
        AND auth.uid()::text = (storage.foldername(name))[1]
    )
    WITH CHECK (
        bucket_id = 'documents'
        AND auth.uid()::text = (storage.foldername(name))[1]
    );

DROP POLICY IF EXISTS "storage_documents_delete_own" ON storage.objects;
CREATE POLICY "storage_documents_delete_own" ON storage.objects
    FOR DELETE TO authenticated
    USING (
        bucket_id = 'documents'
        AND auth.uid()::text = (storage.foldername(name))[1]
    );
