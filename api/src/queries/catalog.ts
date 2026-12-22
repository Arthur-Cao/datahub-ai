/**
 * Read-only catalog queries over the `catalog_search` serving view (ADR-022).
 *
 * Every value is a bound parameter ($1, $2, ...). The permission rule (ADR-009) is applied INSIDE the SQL, before
 * ranking and pagination: for a viewer without restricted access, RESTRICTED column definitions and UC comments are
 * returned as NULL and are not searchable, so their text cannot leak through results, ranking or counts.
 */
import type { Queryable } from "../db.js";
import type { Viewer } from "../viewer.js";

export const OBJECT_TYPES = ["TABLE", "COLUMN"] as const;
export const SENSITIVITIES = ["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED"] as const;
export const SYNC_STATUSES = ["IN_SYNC", "PENDING_PUBLISH", "NOT_PUBLISHED", "DRIFTED", "UNDOCUMENTED", "ORPHANED"] as const;

export interface SearchParams {
  q?: string;
  type?: (typeof OBJECT_TYPES)[number];
  domain?: string;
  schema?: string;
  sensitivity?: (typeof SENSITIVITIES)[number];
  status?: (typeof SYNC_STATUSES)[number];
  page: number;
  pageSize: number;
}

export interface SearchItem {
  objectType: string;
  fullName: string;
  catalogName: string;
  schemaName: string;
  tableName: string;
  columnName: string | null;
  dataType: string | null;
  businessName: string | null;
  businessDefinition: string | null;
  definitionRestricted: boolean;
  dataDomain: string | null;
  dataOwner: string | null;
  sensitivity: string | null;
  syncStatus: string;
}

export interface SearchResult {
  items: SearchItem[];
  /** Number of matches, counted up to RESULT_WINDOW; `totalCapped` means "at least this many". */
  total: number;
  totalCapped: boolean;
  page: number;
  pageSize: number;
}

/** Results beyond this position are not served or counted (like Elasticsearch's max_result_window). */
export const RESULT_WINDOW = 10_000;

/** Escape LIKE wildcards so `_` and `%` typed by the user match literally (identifiers are full of `_`). */
export function escapeLike(text: string): string {
  return text.replace(/[\\%_]/g, (c) => `\\${c}`);
}

/** Collects bound values and returns their placeholders, so SQL is assembled only from fixed fragments. */
class Params {
  readonly values: unknown[] = [];
  add(value: unknown): string {
    this.values.push(value);
    return `$${this.values.length}`;
  }
}

/** Masking expression; `canSee` is the placeholder of the viewer's restricted-access flag. */
const isHidden = (canSee: string) => `(NOT ${canSee}::boolean AND object_type = 'COLUMN' AND sensitivity = 'RESTRICTED')`;

const selectColumns = (canSee: string) => `
  object_type AS "objectType", full_name AS "fullName", catalog_name AS "catalogName",
  schema_name AS "schemaName", table_name AS "tableName", column_name AS "columnName", data_type AS "dataType",
  business_name AS "businessName",
  CASE WHEN ${isHidden(canSee)} THEN NULL ELSE business_definition END AS "businessDefinition",
  ${isHidden(canSee)} AS "definitionRestricted",
  data_domain AS "dataDomain", data_owner AS "dataOwner", sensitivity, sync_status AS "syncStatus"`;

/**
 * Which pre-lowered definition column a viewer may search (fixed names, never user input). The public column has
 * NULL for RESTRICTED column definitions, so their text cannot match, rank or be counted for a business user.
 */
const definitionColumn = (viewer: Viewer) =>
  viewer.canSeeRestricted ? "search_definition_all" : "search_definition_public";

const normalizedQuery = (q?: string) => (q?.trim() ? q.trim().toLowerCase() : null);

function whereClause(viewer: Viewer, p: SearchParams, params: Params): string {
  const conditions: string[] = [];
  const q = normalizedQuery(p.q);
  if (q !== null) {
    const contains = params.add(`%${escapeLike(q)}%`);
    conditions.push(`(search_name LIKE ${contains} OR ${definitionColumn(viewer)} LIKE ${contains})`);
  }
  if (p.type) conditions.push(`object_type = ${params.add(p.type)}`);
  if (p.domain) conditions.push(`data_domain = ${params.add(p.domain)}`);
  if (p.schema) conditions.push(`schema_name = ${params.add(p.schema)}`);
  if (p.sensitivity) conditions.push(`sensitivity = ${params.add(p.sensitivity)}`);
  if (p.status) conditions.push(`sync_status = ${params.add(p.status)}`);
  return conditions.length ? `WHERE ${conditions.join(" AND ")}` : "";
}

export interface BuiltQuery { text: string; values: unknown[] }

/** The page and count statements, exported so the benchmark can EXPLAIN exactly what the API runs. */
export function buildSearchQueries(viewer: Viewer, p: SearchParams): { page: BuiltQuery; count: BuiltQuery } {
  const pp = new Params();
  const canSee = pp.add(viewer.canSeeRestricted);
  const where = whereClause(viewer, p, pp);
  const q = normalizedQuery(p.q);
  // Without a search term the order is the indexed key (object_type DESC, full_name); with one, rank first.
  const orderBy = q === null
    ? "object_type DESC, full_name"
    : `CASE WHEN object_name = ${pp.add(q)} THEN 0
            WHEN object_name LIKE ${pp.add(`${escapeLike(q)}%`)} THEN 1
            WHEN search_name LIKE ${pp.add(`%${escapeLike(q)}%`)} THEN 2
            ELSE 3 END, object_type DESC, full_name`;
  const page = `SELECT ${selectColumns(canSee)} FROM catalog_search ${where}
                ORDER BY ${orderBy} LIMIT ${pp.add(p.pageSize)} OFFSET ${pp.add((p.page - 1) * p.pageSize)}`;

  const cp = new Params();
  const count = `SELECT count(*)::int AS n FROM (SELECT 1 FROM catalog_search ${whereClause(viewer, p, cp)}
                 LIMIT ${cp.add(RESULT_WINDOW + 1)}) matches`;
  return { page: { text: page, values: pp.values }, count: { text: count, values: cp.values } };
}

export async function searchCatalog(db: Queryable, viewer: Viewer, p: SearchParams): Promise<SearchResult> {
  const { page, count } = buildSearchQueries(viewer, p);
  // Independent statements: run them concurrently on two pool connections.
  const [rows, counted] = await Promise.all([
    db.query<SearchItem>(page.text, page.values),
    db.query<{ n: number }>(count.text, count.values),
  ]);
  const n = counted.rows[0]?.n ?? 0;
  return { items: rows.rows, total: Math.min(n, RESULT_WINDOW), totalCapped: n > RESULT_WINDOW,
           page: p.page, pageSize: p.pageSize };
}

export interface TableDetail {
  table: SearchItem & { tableType: string | null; ucComment: string | null; ucLastAltered: string | null;
                        definitionVersion: number | null };
  columns: Array<SearchItem & { ordinalPosition: number | null; ucComment: string | null;
                                definitionVersion: number | null }>;
}

export async function getTable(db: Queryable, viewer: Viewer, catalog: string, schema: string,
                               table: string): Promise<TableDetail | null> {
  const { rows } = await db.query<SearchItem & { tableType: string | null; ucComment: string | null;
                                                 ucLastAltered: string | null; definitionVersion: number | null;
                                                 ordinalPosition: number | null }>(
    `SELECT ${selectColumns("$1")},
       table_type AS "tableType", ordinal_position AS "ordinalPosition",
       CASE WHEN ${isHidden("$1")} THEN NULL ELSE uc_comment END AS "ucComment",
       uc_last_altered AS "ucLastAltered", definition_version AS "definitionVersion"
     FROM catalog_search
     WHERE catalog_name = $2 AND schema_name = $3 AND table_name = $4
     ORDER BY object_type DESC, ordinal_position NULLS LAST, column_name`,
    [viewer.canSeeRestricted, catalog, schema, table]);
  const tableRow = rows.find((r) => r.objectType === "TABLE");
  if (!tableRow) return null;
  const { ordinalPosition: _p, ...t } = tableRow;
  return {
    table: t,
    columns: rows.filter((r) => r.objectType === "COLUMN")
      .map(({ tableType: _tt, ucLastAltered: _ul, ...c }) => c),
  };
}

export interface Overview {
  counts: Record<string, Record<string, number>>;
  facets: { domains: string[]; schemas: Array<{ catalogName: string; schemaName: string }>; sensitivities: string[] };
  lastSync: SyncRun | null;
  lastSuccessfulSync: SyncRun | null;
}

export interface SyncRun {
  runId: number;
  mode: string;
  status: string;
  startedAt: string;
  finishedAt: string | null;
  counts: Record<string, number>;
  message: string | null;
}

const SYNC_RUN_COLUMNS = `run_id::int AS "runId", mode, status, started_at AS "startedAt",
  finished_at AS "finishedAt", counts, message`;

export async function getOverview(db: Queryable): Promise<Overview> {
  const [counts, domains, schemas, last, lastOk] = await Promise.all([
    db.query<{ objectType: string; syncStatus: string; n: number }>(
      `SELECT object_type AS "objectType", sync_status AS "syncStatus", count(*)::int AS n
       FROM catalog_search GROUP BY 1, 2`),
    db.query<{ d: string }>("SELECT DISTINCT data_domain AS d FROM catalog_search WHERE data_domain IS NOT NULL ORDER BY 1"),
    db.query<{ catalogName: string; schemaName: string }>(
      `SELECT DISTINCT catalog_name AS "catalogName", schema_name AS "schemaName" FROM catalog_search ORDER BY 1, 2`),
    db.query<SyncRun>(`SELECT ${SYNC_RUN_COLUMNS} FROM metadata_sync_runs ORDER BY run_id DESC LIMIT 1`),
    db.query<SyncRun>(`SELECT ${SYNC_RUN_COLUMNS} FROM metadata_sync_runs WHERE status = 'SUCCEEDED'
                       ORDER BY run_id DESC LIMIT 1`),
  ]);
  const byType: Record<string, Record<string, number>> = {};
  for (const type of OBJECT_TYPES) {
    byType[type] = Object.fromEntries(SYNC_STATUSES.map((s) => [s, 0]));
  }
  for (const r of counts.rows) {
    const bucket = byType[r.objectType];
    if (bucket) bucket[r.syncStatus] = r.n;
  }
  return {
    counts: byType,
    facets: { domains: domains.rows.map((r) => r.d), schemas: schemas.rows, sensitivities: [...SENSITIVITIES] },
    lastSync: last.rows[0] ?? null,
    lastSuccessfulSync: lastOk.rows[0] ?? null,
  };
}

export async function listSyncRuns(db: Queryable, limit: number): Promise<SyncRun[]> {
  const { rows } = await db.query<SyncRun>(
    `SELECT ${SYNC_RUN_COLUMNS} FROM metadata_sync_runs ORDER BY run_id DESC LIMIT $1`, [limit]);
  return rows;
}
