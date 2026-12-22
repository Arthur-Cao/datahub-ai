/**
 * /api/activity (Phase 6, ADR-031): record behaviour events and read "recently viewed" and "popular datasets".
 *
 * Identity comes only from the session (currentUser): the body has no user field, and an unknown field is a 400.
 * Minimal data (NFR9): event type, catalog object or normalised search keyword, time. Nothing else is stored.
 */
import { Router } from "express";
import { z } from "zod";
import { currentUser, currentViewer, requireJson, requireUser } from "../auth/middleware.js";
import type { Database, Queryable } from "../db.js";
import { HttpError } from "../errors.js";
import type { AuthUser, Viewer } from "../viewer.js";

/** The same event (user, type, object or keyword) within this many seconds is recorded once. */
export const DEDUPE_SECONDS = 30;
/** A table is listed as popular only if at least this many different people viewed it (no single-viewer rows). */
export const MIN_POPULAR_VIEWERS = 2;
export const KEYWORD_MAX = 100;

const IDENT = "[a-z_][a-z0-9_]*";
const tableName = z.string().max(767).regex(new RegExp(`^${IDENT}\\.${IDENT}\\.${IDENT}$`),
                                            "must be catalog.schema.table");
const columnName = z.string().max(1023).regex(new RegExp(`^${IDENT}\\.${IDENT}\\.${IDENT}\\.${IDENT}$`),
                                              "must be catalog.schema.table.column");

/** Trimmed, lower case, single spaces, at most KEYWORD_MAX characters (code points); the DB CHECK agrees. */
export function normaliseKeyword(raw: string): string {
  const collapsed = raw.trim().toLowerCase().replace(/\s+/g, " ");
  return Array.from(collapsed).slice(0, KEYWORD_MAX).join("").trimEnd();
}

// Whitespace (tabs, newlines) is collapsed first; any control character left after that is refused.
const keyword = z.string().max(1000).transform(normaliseKeyword)
  .pipe(z.string().min(1, "must not be empty").regex(/^[^\p{Cc}]*$/u, "must not contain control characters"));

export const activityBody = z.discriminatedUnion("actionType", [
  z.object({ actionType: z.literal("SEARCH"), keyword }).strict(),
  z.object({ actionType: z.literal("VIEW_TABLE"), fullName: tableName }).strict(),
  z.object({ actionType: z.literal("VIEW_COLUMN"), fullName: columnName }).strict(),
  z.object({ actionType: z.literal("CLICK_RECOMMENDATION"), fullName: tableName }).strict(),
]);
export type ActivityEvent = z.infer<typeof activityBody>;

const recentQuery = z.object({ limit: z.coerce.number().int().min(1).max(50).default(8) }).strict();
const popularQuery = z.object({
  days: z.coerce.number().int().min(1).max(365).default(30),
  limit: z.coerce.number().int().min(1).max(50).default(8),
}).strict();

export type RecordOutcome = "RECORDED" | "DUPLICATE" | "NOT_RECORDED";

/**
 * Record one event for the signed-in user. The object must be in the catalog (404 otherwise). A column view of a
 * RESTRICTED column by someone who may not read it is accepted but not stored (ADR-009): it must not feed
 * recommendations. Duplicates are dropped under a per-user advisory lock, so concurrent requests (double clicks,
 * React StrictMode) cannot both pass the check.
 */
export async function recordActivity(db: Database, user: AuthUser, viewer: Viewer,
                                     event: ActivityEvent): Promise<RecordOutcome> {
  let parts: (string | null)[] = [null, null, null, null];
  if (event.actionType !== "SEARCH") {
    const objectType = event.actionType === "VIEW_COLUMN" ? "COLUMN" : "TABLE";
    const { rows: [object] } = await db.query<{ sensitivity: string | null }>(
      "SELECT sensitivity FROM catalog_search WHERE object_type = $1 AND full_name = $2", [objectType, event.fullName]);
    if (!object) throw new HttpError(404, "NOT_FOUND", `${objectType.toLowerCase()} ${event.fullName} not found`);
    if (objectType === "COLUMN" && object.sensitivity === "RESTRICTED" && !viewer.canSeeRestricted) {
      return "NOT_RECORDED";
    }
    const names = event.fullName.split(".");
    parts = [names[0]!, names[1]!, names[2]!, names[3] ?? null];
  }
  const keywordValue = event.actionType === "SEARCH" ? event.keyword : null;
  return db.transaction(async (tx) => {
    await tx.query("SELECT pg_advisory_xact_lock(hashtextextended('user_activity:' || $1::text, 0))", [user.userId]);
    const { rowCount } = await tx.query(
      `INSERT INTO user_activity (user_id, action_type, catalog_name, schema_name, table_name, column_name,
                                  search_keyword)
       SELECT $1::text, $2::text, $3::text, $4::text, $5::text, $6::text, $7::text
        WHERE NOT EXISTS (
          SELECT 1 FROM user_activity
           WHERE user_id = $1 AND action_type = $2
             AND catalog_name IS NOT DISTINCT FROM $3 AND schema_name IS NOT DISTINCT FROM $4
             AND table_name IS NOT DISTINCT FROM $5 AND column_name IS NOT DISTINCT FROM $6
             AND search_keyword IS NOT DISTINCT FROM $7
             AND occurred_at > now() - make_interval(secs => $8))`,
      [user.userId, event.actionType, ...parts, keywordValue, DEDUPE_SECONDS]);
    return rowCount ? "RECORDED" : "DUPLICATE";
  });
}

export interface ActivityTable {
  fullName: string; catalogName: string; schemaName: string; tableName: string; businessName: string | null;
  dataDomain: string | null; syncStatus: string;
}
export interface RecentTable extends ActivityTable { lastViewedAt: Date }
export interface PopularTable extends ActivityTable { viewers: number; views: number }

const TABLE_COLUMNS = `cs.full_name AS "fullName", cs.catalog_name AS "catalogName", cs.schema_name AS "schemaName",
  cs.table_name AS "tableName", cs.business_name AS "businessName", cs.data_domain AS "dataDomain",
  cs.sync_status AS "syncStatus"`;
/** Joined with the catalog, so tables that no longer exist drop out. Table-level fields only (no definitions). */
const JOIN_CATALOG = `JOIN catalog_search cs ON cs.object_type = 'TABLE' AND cs.catalog_name = a.catalog_name
  AND cs.schema_name = a.schema_name AND cs.table_name = a.table_name`;

/** The user's own most recently viewed tables (a table or one of its columns), newest first, one row per table. */
export async function recentTables(db: Queryable, user: AuthUser, limit: number): Promise<RecentTable[]> {
  const { rows } = await db.query<RecentTable>(
    `SELECT ${TABLE_COLUMNS}, a.last_viewed_at AS "lastViewedAt"
       FROM (SELECT catalog_name, schema_name, table_name, max(occurred_at) AS last_viewed_at
               FROM user_activity WHERE user_id = $1 AND action_type IN ('VIEW_TABLE', 'VIEW_COLUMN')
              GROUP BY 1, 2, 3) a
       ${JOIN_CATALOG}
      ORDER BY a.last_viewed_at DESC, cs.full_name LIMIT $2`, [user.userId, limit]);
  return rows;
}

/**
 * Tables viewed by the most different people in the last `days` days (then by views). Aggregates only: no user
 * appears in the result, and a table seen by fewer than MIN_POPULAR_VIEWERS people is not listed.
 *
 * Two hash aggregations (per table and user, then per table) instead of count(DISTINCT user_id): the DISTINCT
 * version sorts every event on text keys and spilled to disk at 66k events (measured 770 ms vs ~220 ms).
 */
export async function popularTables(db: Queryable, days: number, limit: number): Promise<PopularTable[]> {
  const { rows } = await db.query<PopularTable>(
    `SELECT ${TABLE_COLUMNS}, a.viewers, a.views
       FROM (SELECT catalog_name, schema_name, table_name, count(*)::int AS viewers, sum(n)::int AS views
               FROM (SELECT catalog_name, schema_name, table_name, user_id, count(*) AS n
                       FROM user_activity
                      WHERE action_type = 'VIEW_TABLE' AND occurred_at >= now() - make_interval(days => $1)
                      GROUP BY 1, 2, 3, 4) per_user
              GROUP BY 1, 2, 3 HAVING count(*) >= $2) a
       ${JOIN_CATALOG}
      ORDER BY a.viewers DESC, a.views DESC, cs.full_name LIMIT $3`, [days, MIN_POPULAR_VIEWERS, limit]);
  return rows;
}

/**
 * "Popular" is the same for every user and changes slowly, so results are cached briefly in memory, per (days,
 * limit). Single-flight: concurrent misses share one query. A failed query is not cached. Per API process.
 */
export class PopularCache {
  private readonly entries = new Map<string, { at: number; value: Promise<PopularTable[]> }>();
  constructor(private readonly ttlMs: number, private readonly now: () => number = Date.now) {}

  get(db: Queryable, days: number, limit: number): Promise<PopularTable[]> {
    const key = `${days}:${limit}`;
    const hit = this.entries.get(key);
    if (hit && this.now() - hit.at < this.ttlMs) return hit.value;
    const value = popularTables(db, days, limit);
    if (this.ttlMs > 0) {
      this.entries.set(key, { at: this.now(), value });
      value.catch(() => this.entries.delete(key));
    }
    return value;
  }
}

export const DEFAULT_POPULAR_CACHE_MS = 60_000;

export function activityRouter(db: Database, { popularCacheMs = DEFAULT_POPULAR_CACHE_MS } = {}): Router {
  const popular = new PopularCache(popularCacheMs);
  const r = Router();
  r.use("/activity", requireUser);

  r.post("/activity", requireJson, async (req, res) => {
    const event = activityBody.parse(req.body);
    await recordActivity(db, currentUser(res), currentViewer(res), event);
    res.status(204).end();      // fire-and-forget for the UI: recorded, duplicate and not-recorded look the same
  });

  r.get("/activity/recent", async (req, res) => {
    const { limit } = recentQuery.parse(req.query);
    res.json({ items: await recentTables(db, currentUser(res), limit) });
  });

  r.get("/activity/popular", async (req, res) => {
    const { days, limit } = popularQuery.parse(req.query);
    res.json({ days, minViewers: MIN_POPULAR_VIEWERS, items: await popular.get(db, days, limit) });
  });

  return r;
}
