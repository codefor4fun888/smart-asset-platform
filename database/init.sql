CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS assets (
    id UUID PRIMARY KEY,
    original_name TEXT NOT NULL,
    media_type TEXT NOT NULL,
    storage_uri TEXT NOT NULL UNIQUE,
    size_bytes BIGINT NOT NULL CHECK (size_bytes > 0),

    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN (
            'pending', 'processing', 'done', 'failed'
        )),

    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    summary TEXT,
    error_message TEXT,

    text_embedding vector(768),
    multimodal_embedding vector(1408),

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS assets_pending_idx
    ON assets (created_at)
    WHERE status = 'pending';

CREATE INDEX IF NOT EXISTS assets_text_hnsw
    ON assets USING hnsw
    (text_embedding vector_cosine_ops);

CREATE INDEX IF NOT EXISTS assets_multimodal_hnsw
    ON assets USING hnsw
    (multimodal_embedding vector_cosine_ops);