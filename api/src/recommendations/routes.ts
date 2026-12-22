/**
 * GET /api/recommendations (Phase 7, ADR-032): the signed-in user's precomputed recommendations.
 *
 * The Python batch job (`recommendations generate`) writes them; the API only reads the caller's own rows (user from
 * the session, never a parameter). Joined with the catalog, so a table that no longer exists drops out. The reason is
 * structured (code + table or domain) and the response carries table-level fields only, never definitions.
 */
import { Router } from "express";
import { z } from "zod";
import { currentUser, requireUser } from "../auth/middleware.js";
import type { Queryable } from "../db.js";
import type { AuthUser } from "../viewer.js";

const query = z.object({ limit: z.coerce.number().int().min(1).max(20).default(5) }).strict();

export interface RecommendationView {
  rank: number; fullName: string; catalogName: string; schemaName: string; tableName: string;
  businessName: string | null; dataDomain: string | null; syncStatus: string; strategy: string;
  reason: { code: string; table: string | null; tableBusinessName: string | null; domain: string | null };
}

interface Row extends Omit<RecommendationView, "reason"> {
  reasonCode: string; reasonTable: string | null; reasonTableBusinessName: string | null; reasonDomain: string | null;
}

export async function recommendationsFor(db: Queryable, user: AuthUser, limit: number) {
  const [{ rows }, { rows: [run] }] = await Promise.all([
    db.query<Row>(
      `SELECT r.rank, cs.full_name AS "fullName", cs.catalog_name AS "catalogName", cs.schema_name AS "schemaName",
              cs.table_name AS "tableName", cs.business_name AS "businessName", cs.data_domain AS "dataDomain",
              cs.sync_status AS "syncStatus", r.strategy, r.reason_code AS "reasonCode",
              r.reason_table AS "reasonTable", rt.business_name AS "reasonTableBusinessName",
              r.reason_domain AS "reasonDomain"
         FROM recommendation_results r
         JOIN catalog_search cs ON cs.object_type = 'TABLE' AND cs.catalog_name = r.catalog_name
                               AND cs.schema_name = r.schema_name AND cs.table_name = r.table_name
         LEFT JOIN catalog_search rt ON rt.object_type = 'TABLE' AND rt.full_name = r.reason_table
        WHERE r.user_id = $1
        ORDER BY r.rank LIMIT $2`, [user.userId, limit]),
    db.query<{ generatedAt: Date }>(
      `SELECT as_of AS "generatedAt" FROM recommendation_runs WHERE kind = 'GENERATE' ORDER BY run_id DESC LIMIT 1`),
  ]);
  const items: RecommendationView[] = rows.map(({ reasonCode, reasonTable, reasonTableBusinessName, reasonDomain,
                                                   ...rest }) => ({
    ...rest,
    reason: { code: reasonCode, table: reasonTable, tableBusinessName: reasonTableBusinessName, domain: reasonDomain },
  }));
  return { generatedAt: run?.generatedAt ?? null, items };
}

export function recommendationsRouter(db: Queryable): Router {
  const r = Router();
  r.get("/recommendations", requireUser, async (req, res) => {
    const { limit } = query.parse(req.query);
    res.json(await recommendationsFor(db, currentUser(res), limit));
  });
  return r;
}
