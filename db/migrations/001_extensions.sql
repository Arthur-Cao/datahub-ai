-- 001: database extensions.
-- pgvector provides the `vector` type used for metadata embeddings (Phase 8).
-- Enabling it now proves the Docker image is correct before any data depends on it.
CREATE EXTENSION IF NOT EXISTS vector;
