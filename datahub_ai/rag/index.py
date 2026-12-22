"""Build metadata chunks and keep their embeddings up to date (Phase 8a, ADR-033).

Incremental, like a CDC merge: each chunk has a SHA-256 over everything that affects retrieval or answers (model,
restricted flag, embedded text, business name and definition). New -> INSERT, changed -> UPDATE (re-embed), unchanged
-> skipped, object gone from Unity Catalog (ORPHANED) or removed -> DELETE. One transaction with an EXCLUSIVE lock
(readers, i.e. the API, are not blocked; a second indexer waits).

Permission rule (ADR-033): a RESTRICTED column is its own chunk, marked `restricted`. Table chunks list only the
names of non-restricted columns, so a viewer without restricted access cannot even discover a restricted column
through the assistant.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Callable

import psycopg
from psycopg.types.json import Jsonb

from .embedding import to_pgvector


@dataclass(frozen=True)
class Chunk:
    object_type: str
    full_name: str
    table_full_name: str
    business_name: str | None
    business_definition: str | None
    restricted: bool
    content: str

    def digest(self, model: str) -> str:
        parts = [model, str(self.restricted), self.content, self.business_name or "", self.business_definition or ""]
        return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def _sentence(*parts: str | None) -> str:
    return " ".join(p.strip().rstrip(".") + "." for p in parts if p and p.strip())


def build_chunks(conn: psycopg.Connection) -> list[Chunk]:
    """One chunk per table and column that exists in Unity Catalog, from the live reconciliation views."""
    columns = conn.execute(
        "SELECT full_name, catalog_name || '.' || schema_name || '.' || table_name, column_name, business_name, "
        "business_definition, sensitivity FROM catalog_column_entries WHERE sync_status <> 'ORPHANED' "
        "ORDER BY full_name").fetchall()
    tables = conn.execute(
        "SELECT full_name, table_name, business_name, business_definition, data_domain FROM catalog_table_entries "
        "WHERE sync_status <> 'ORPHANED' ORDER BY full_name").fetchall()
    table_names = {full: (business or name) for full, name, business, _, _ in tables}

    chunks: list[Chunk] = []
    visible_columns: dict[str, list[str]] = {}
    for full, table_full, column, business, definition, sensitivity in columns:
        if table_full not in table_names:
            continue
        restricted = sensitivity == "RESTRICTED"
        if not restricted:
            visible_columns.setdefault(table_full, []).append(column)
        content = _sentence(business or column, column, definition,
                            f"In {table_names[table_full]} ({table_full.split('.', 1)[1]})")
        chunks.append(Chunk("COLUMN", full, table_full, business, definition, restricted, content))
    for full, name, business, definition, domain in tables:
        cols = visible_columns.get(full, [])
        content = _sentence(business or name, name, definition, domain,
                            f"Columns: {', '.join(cols)}" if cols else None)
        chunks.append(Chunk("TABLE", full, full, business, definition, False, content[:4000]))
    return chunks


@dataclass
class IndexReport:
    model: str
    chunks: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    deleted: int = 0
    index_rebuilt: bool = False

    def to_dict(self) -> dict:
        return {"model": self.model, "chunks": self.chunks, "inserted": self.inserted, "updated": self.updated,
                "unchanged": self.unchanged, "deleted": self.deleted, "index_rebuilt": self.index_rebuilt}


HNSW_INDEX = "metadata_chunks_embedding_hnsw"
CREATE_HNSW_INDEX = f"CREATE INDEX {HNSW_INDEX} ON metadata_chunks USING hnsw (embedding vector_cosine_ops)"
REBUILD_MIN_ROWS = 1000
REBUILD_FRACTION = 0.2


def should_rebuild(changed: int, total: int) -> bool:
    """Rebuild the HNSW graph instead of inserting into it when many rows change.

    Inserting row by row into an HNSW graph costs a graph search per row; building it once over all rows is much
    cheaper (measured on 50k chunks: ~7 ms per inserted row vs ~66 s for a full build, so break-even near 20%).
    """
    return changed >= REBUILD_MIN_ROWS and changed >= REBUILD_FRACTION * total


def index_metadata(conn: psycopg.Connection, model: str, embed_batch: Callable[[list[str]], list[list[float]]],
                   *, rebuild_index: bool | None = None) -> IndexReport:
    """Bring metadata_chunks in line with the catalog, re-embedding only chunks whose content changed.

    `rebuild_index`: None decides by `should_rebuild`; True/False force it (tests). A rebuild drops the HNSW index
    inside the transaction (ACCESS EXCLUSIVE lock), so assistant queries wait until it commits.
    """
    report = IndexReport(model=model)
    with conn.transaction():
        conn.execute("LOCK TABLE metadata_chunks IN EXCLUSIVE MODE")
        existing = {(t, n): h for t, n, h in conn.execute(
            "SELECT object_type, full_name, content_hash FROM metadata_chunks")}
        chunks = build_chunks(conn)
        report.chunks = len(chunks)
        pending: list[tuple[Chunk, str]] = []
        for c in chunks:
            digest = c.digest(model)
            old = existing.pop((c.object_type, c.full_name), None)
            if old == digest:
                report.unchanged += 1
                continue
            if old is None:
                report.inserted += 1
            else:
                report.updated += 1
            pending.append((c, digest))
        vectors = embed_batch([c.content for c, _ in pending]) if pending else []
        upserts = [(c.object_type, c.full_name, c.table_full_name, c.business_name, c.business_definition,
                    c.restricted, c.content, digest, model, to_pgvector(vec))
                   for (c, digest), vec in zip(pending, vectors, strict=True)]
        rebuild = should_rebuild(len(upserts), len(chunks)) if rebuild_index is None else rebuild_index
        if rebuild:
            conn.execute(f"DROP INDEX {HNSW_INDEX}")
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO metadata_chunks (object_type, full_name, table_full_name, business_name, "
                "business_definition, restricted, content, content_hash, embedding_model, embedding) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector) "
                "ON CONFLICT (object_type, full_name) DO UPDATE SET table_full_name = EXCLUDED.table_full_name, "
                "business_name = EXCLUDED.business_name, business_definition = EXCLUDED.business_definition, "
                "restricted = EXCLUDED.restricted, content = EXCLUDED.content, content_hash = EXCLUDED.content_hash, "
                "embedding_model = EXCLUDED.embedding_model, embedding = EXCLUDED.embedding, updated_at = now()",
                upserts)
            stale = list(existing)
            if stale:
                cur.executemany("DELETE FROM metadata_chunks WHERE object_type = %s AND full_name = %s", stale)
        report.deleted = len(stale)
        if rebuild:
            conn.execute(CREATE_HNSW_INDEX)
        report.index_rebuilt = rebuild
        conn.execute("INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details) "
                     "VALUES (NULL, 'RAG_INDEXED', 'METADATA_CHUNKS', NULL, %s)",
                     (Jsonb({"via": "cli", **report.to_dict()}),))
    return report
