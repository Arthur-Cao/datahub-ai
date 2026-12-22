"""Metadata chunks and the incremental index (migration 014): permissions, re-embedding, stale deletion."""

from __future__ import annotations

from pathlib import Path

import psycopg
import pytest

from datahub_ai.db import connect
from datahub_ai.definitions import import_definitions
from datahub_ai.ingestion import validate_dictionary
from datahub_ai.rag import MOCK_MODEL, build_chunks, index_metadata, mock_embed, mock_embed_batch, to_pgvector
from datahub_ai.rag.index import should_rebuild
from datahub_ai.rag.local_model import LOCAL_MODEL, LocalEmbedder, default_model_dir, verify_model
from datahub_ai.sync import Syncer, SyncMode

pytestmark = pytest.mark.integration

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"


@pytest.fixture
def indexed_db(db, pg_settings, baseline_provider):
    Syncer(baseline_provider, lambda: connect(pg_settings)).run(SyncMode.FULL)
    result = validate_dictionary(SAMPLE / "data_dictionary.xlsx", baseline_provider)
    import_definitions(db, result.changes, file_name="data_dictionary.xlsx")
    return db


def test_first_index_creates_one_chunk_per_object_then_nothing_changes(indexed_db):
    report = index_metadata(indexed_db, MOCK_MODEL, mock_embed_batch)
    assert report.to_dict() == {"model": MOCK_MODEL, "chunks": 249, "inserted": 249, "updated": 0, "unchanged": 0,
                                "deleted": 0, "index_rebuilt": False}
    again = index_metadata(indexed_db, MOCK_MODEL, mock_embed_batch)
    assert (again.inserted, again.updated, again.unchanged, again.deleted) == (0, 0, 249, 0)
    counts = dict(indexed_db.execute("SELECT object_type, count(*) FROM metadata_chunks GROUP BY 1").fetchall())
    assert counts == {"TABLE": 16, "COLUMN": 233}
    (n,) = indexed_db.execute("SELECT count(*) FROM audit_logs WHERE action = 'RAG_INDEXED'").fetchone()
    assert n == 2


def test_restricted_columns_are_marked_and_never_named_in_table_chunks(indexed_db):
    index_metadata(indexed_db, MOCK_MODEL, mock_embed_batch)
    restricted = {r[0] for r in indexed_db.execute(
        "SELECT full_name FROM catalog_column_entries WHERE sensitivity = 'RESTRICTED'")}
    assert restricted
    flagged = {r[0] for r in indexed_db.execute("SELECT full_name FROM metadata_chunks WHERE restricted")}
    assert flagged == restricted
    for (content,) in indexed_db.execute("SELECT content FROM metadata_chunks WHERE object_type = 'TABLE'"):
        for name in restricted:
            assert name.rsplit(".", 1)[1] not in content.split("Columns:", 1)[-1].replace(",", " ").split()
    for chunk in build_chunks(indexed_db):
        assert chunk.object_type == "COLUMN" or not chunk.restricted


def test_a_changed_definition_is_re_embedded(indexed_db):
    index_metadata(indexed_db, MOCK_MODEL, mock_embed_batch)
    name = "ecommerce_dev.sales.customer_order.order_amount"
    before = indexed_db.execute("SELECT content_hash, embedding::text FROM metadata_chunks WHERE full_name = %s",
                                (name,)).fetchone()
    indexed_db.execute("UPDATE column_definitions SET business_definition = 'Total paid by the customer, in EUR.' "
                       "WHERE full_name = %s", (name,))
    report = index_metadata(indexed_db, MOCK_MODEL, mock_embed_batch)
    assert (report.updated, report.inserted, report.deleted) == (1, 0, 0)
    after = indexed_db.execute("SELECT content_hash, embedding::text, business_definition FROM metadata_chunks "
                               "WHERE full_name = %s", (name,)).fetchone()
    assert after[0] != before[0] and after[1] != before[1] and after[2] == "Total paid by the customer, in EUR."


def test_a_sensitivity_change_alone_updates_the_restricted_flag(indexed_db):
    index_metadata(indexed_db, MOCK_MODEL, mock_embed_batch)
    name = "ecommerce_dev.sales.customer_order.order_amount"
    indexed_db.execute("UPDATE column_definitions SET sensitivity = 'RESTRICTED' WHERE full_name = %s", (name,))
    assert index_metadata(indexed_db, MOCK_MODEL, mock_embed_batch).updated >= 1
    (flag,) = indexed_db.execute("SELECT restricted FROM metadata_chunks WHERE full_name = %s", (name,)).fetchone()
    assert flag is True


def test_objects_gone_from_unity_catalog_lose_their_chunks(indexed_db):
    index_metadata(indexed_db, MOCK_MODEL, mock_embed_batch)
    table = "ecommerce_dev.sales.refund_history"
    indexed_db.execute("UPDATE uc_tables SET is_deleted = true, deleted_at = now() WHERE full_name = %s", (table,))
    indexed_db.execute("UPDATE uc_columns SET is_deleted = true, deleted_at = now() WHERE table_id = "
                       "(SELECT table_id FROM uc_tables WHERE full_name = %s)", (table,))
    report = index_metadata(indexed_db, MOCK_MODEL, mock_embed_batch)
    (left,) = indexed_db.execute("SELECT count(*) FROM metadata_chunks WHERE table_full_name = %s", (table,)).fetchone()
    assert left == 0 and report.deleted > 1 and report.chunks == 249 - report.deleted


def test_constraints(indexed_db):
    index_metadata(indexed_db, MOCK_MODEL, mock_embed_batch)
    with pytest.raises(psycopg.errors.CheckViolation):
        indexed_db.execute("UPDATE metadata_chunks SET restricted = true WHERE object_type = 'TABLE'")
    with pytest.raises(psycopg.errors.DataException):
        indexed_db.execute("UPDATE metadata_chunks SET embedding = '[1,2,3]' WHERE object_type = 'TABLE'")


def test_rebuild_rule():
    assert not should_rebuild(999, 1000)          # below the minimum row count
    assert should_rebuild(1000, 5000)             # 20% of the rows
    assert not should_rebuild(1000, 5001)
    assert should_rebuild(50_000, 50_000)         # first build or a model change


def test_a_forced_rebuild_recreates_the_hnsw_index_and_it_is_used(indexed_db):
    report = index_metadata(indexed_db, MOCK_MODEL, mock_embed_batch, rebuild_index=True)
    assert report.index_rebuilt and report.inserted == 249
    (indexdef,) = indexed_db.execute(
        "SELECT indexdef FROM pg_indexes WHERE indexname = 'metadata_chunks_embedding_hnsw'").fetchone()
    assert "hnsw (embedding vector_cosine_ops)" in indexdef
    with indexed_db.transaction():
        indexed_db.execute("SET LOCAL enable_seqscan = off")
        plan = "\n".join(r[0] for r in indexed_db.execute(
            "EXPLAIN SELECT full_name FROM metadata_chunks ORDER BY embedding <=> %s::vector LIMIT 5",
            (to_pgvector(mock_embed("order amount")),)))
    assert "metadata_chunks_embedding_hnsw" in plan


@pytest.mark.skipif(bool(verify_model(default_model_dir())), reason="local model not downloaded")
def test_switching_to_the_local_model_re_embeds_every_chunk(indexed_db):
    index_metadata(indexed_db, MOCK_MODEL, mock_embed_batch)
    report = index_metadata(indexed_db, LOCAL_MODEL, LocalEmbedder().embed_batch)
    assert (report.updated, report.unchanged) == (249, 0)                 # the model is part of the content hash
    (models,) = indexed_db.execute("SELECT array_agg(DISTINCT embedding_model) FROM metadata_chunks").fetchone()
    assert models == [LOCAL_MODEL]
