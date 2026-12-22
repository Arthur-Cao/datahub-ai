-- 014: metadata chunks and embeddings for the assistant (Phase 8a, ADR-033).
--
-- metadata_chunks  One chunk per table and per column that exists in Unity Catalog (catalog metadata is short, so an
--                  object is one chunk). `content` is the text that was embedded; `business_definition` is kept
--                  separately for answers and citations. Written only by the Python job `rag index`, incrementally:
--                  re-embedded when `content_hash` changes, deleted when the object disappears.
--
-- `restricted` marks chunks whose text a viewer without restricted access must never receive (RESTRICTED column
-- chunks). Table chunks never contain restricted column names or definitions, so they are never restricted.
-- The API filters `restricted` IN SQL before ranking (ADR-024, ADR-033) and can only read this table.

CREATE TABLE metadata_chunks (
    chunk_id             BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    object_type          TEXT        NOT NULL CHECK (object_type IN ('TABLE', 'COLUMN')),
    full_name            TEXT        NOT NULL,
    table_full_name      TEXT        NOT NULL,              -- the table itself, or the column's table (links)
    business_name        TEXT,
    business_definition  TEXT,
    restricted           BOOLEAN     NOT NULL,
    content              TEXT        NOT NULL CHECK (char_length(content) BETWEEN 1 AND 4000),
    content_hash         TEXT        NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    embedding_model      TEXT        NOT NULL,
    embedding            vector(384) NOT NULL,
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (object_type, full_name),
    CHECK (object_type = 'COLUMN' OR NOT restricted)
);

-- Approximate nearest-neighbour search by cosine distance (`<=>`).
CREATE INDEX metadata_chunks_embedding_hnsw ON metadata_chunks USING hnsw (embedding vector_cosine_ops);

GRANT SELECT ON metadata_chunks TO datahub_readonly;
