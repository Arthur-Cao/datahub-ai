"""Metadata assistant, batch side (Phase 8a): chunks, mock embeddings, incremental pgvector index."""

from .embedding import (DIMENSIONS, MOCK_MODEL, EmbeddingConfigError, embedder_from_env, fnv1a_32, mock_embed,
                        to_pgvector, tokens)
from .index import Chunk, IndexReport, build_chunks, index_metadata

__all__ = ["DIMENSIONS", "MOCK_MODEL", "Chunk", "EmbeddingConfigError", "IndexReport", "build_chunks",
           "embedder_from_env", "fnv1a_32", "index_metadata", "mock_embed", "to_pgvector", "tokens"]
