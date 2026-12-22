/**
 * Permission-aware vector retrieval (Phase 8a, ADR-033).
 *
 * The permission rule is part of the WHERE clause, so restricted chunks are never candidates for a viewer without
 * restricted access -- not filtered out after ranking (ADR-024). With an HNSW index a filter can leave fewer than k
 * rows from the approximate scan; `hnsw.iterative_scan` makes pgvector keep scanning until k rows pass the filter.
 */
import type { Database } from "../db.js";
import { HttpError } from "../errors.js";
import type { Viewer } from "../viewer.js";
import type { RetrievedChunk } from "./answerer.js";
import type { Embedder } from "./embedder.js";
import { toPgVector } from "./embedding.js";

export const TOP_K = 8;

export async function retrieve(db: Database, embedder: Embedder, viewer: Viewer, question: string,
                               k = TOP_K): Promise<RetrievedChunk[]> {
  const vec = await embedder.embed(question);
  if (vec === null) return [];                       // only stop words: nothing to search for
  const rows = await db.transaction(async (tx) => {
    await tx.query("SET LOCAL hnsw.ef_search = 100");
    await tx.query("SET LOCAL hnsw.iterative_scan = strict_order");
    const { rows } = await tx.query<RetrievedChunk>(
      `SELECT object_type AS "objectType", full_name AS "fullName", table_full_name AS "tableFullName",
              business_name AS "businessName", business_definition AS "businessDefinition", restricted,
              1 - (embedding <=> $1::vector) AS score
         FROM metadata_chunks
        WHERE embedding_model = $2 AND (NOT restricted OR $3::boolean)
        ORDER BY embedding <=> $1::vector, full_name
        LIMIT $4`, [toPgVector(vec), embedder.model, viewer.canSeeRestricted, k]);
    return rows;
  });
  if (rows.length === 0) {
    // Never compare vectors from different models: if the index was built with another model, say so.
    const { rows: built } = await db.query<{ ok: boolean }>(
      "SELECT EXISTS (SELECT 1 FROM metadata_chunks WHERE embedding_model = $1) AS ok", [embedder.model]);
    if (!built[0]?.ok) {
      throw new HttpError(503, "INDEX_NOT_READY",
                          `the assistant index has not been built with ${embedder.model}; run: python -m datahub_ai rag index`);
    }
  }
  return rows;
}
