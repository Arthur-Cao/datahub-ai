/**
 * Catalog routes: validate input with zod, call a query, return JSON. Read-only GETs.
 * Everything except /health requires a signed-in user; the viewer comes from the session (currentViewer).
 */
import { Router } from "express";
import { z } from "zod";
import { currentViewer, requireUser } from "./auth/middleware.js";
import type { Queryable } from "./db.js";
import { HttpError } from "./errors.js";
import {
  getOverview, getTable, listSyncRuns, OBJECT_TYPES, RESULT_WINDOW, searchCatalog, SENSITIVITIES, SYNC_STATUSES,
} from "./queries/catalog.js";

const IDENT = /^[a-z_][a-z0-9_]*$/;
const optionalText = (max: number) => z.string().trim().max(max).optional().transform((v) => (v ? v : undefined));

const searchQuery = z.object({
  q: optionalText(100),
  type: z.enum(OBJECT_TYPES).optional(),
  domain: optionalText(100),
  schema: z.string().regex(IDENT).max(255).optional(),
  sensitivity: z.enum(SENSITIVITIES).optional(),
  status: z.enum(SYNC_STATUSES).optional(),
  page: z.coerce.number().int().min(1).default(1),
  pageSize: z.coerce.number().int().min(1).max(100).default(20),
}).strict().refine((p) => p.page * p.pageSize <= RESULT_WINDOW, {
  path: ["page"],
  message: `only the first ${RESULT_WINDOW} results can be paged through; refine the search or filters`,
});

const tableName = z.string().max(767).transform((s) => s.split(".")).pipe(
  z.tuple([z.string().regex(IDENT), z.string().regex(IDENT), z.string().regex(IDENT)]));

const syncRunsQuery = z.object({ limit: z.coerce.number().int().min(1).max(100).default(10) }).strict();

export function catalogRouter(db: Queryable): Router {
  const r = Router();

  r.get("/health", async (_req, res) => {
    await db.query("SELECT 1");
    res.json({ status: "ok", database: "ok" });
  });

  r.use(requireUser);

  r.get("/catalog/overview", async (_req, res) => {
    res.json(await getOverview(db));
  });

  r.get("/search", async (req, res) => {
    const params = searchQuery.parse(req.query);
    res.json(await searchCatalog(db, currentViewer(res), params));
  });

  r.get("/tables/:fullName", async (req, res) => {
    const parsed = tableName.safeParse(req.params.fullName);
    if (!parsed.success) throw new HttpError(400, "INVALID_REQUEST", "fullName must be catalog.schema.table");
    const [catalog, schema, table] = parsed.data;
    const detail = await getTable(db, currentViewer(res), catalog, schema, table);
    if (!detail) throw new HttpError(404, "NOT_FOUND", `table ${parsed.data.join(".")} not found`);
    res.json(detail);
  });

  r.get("/sync-runs", async (req, res) => {
    const { limit } = syncRunsQuery.parse(req.query);
    res.json({ items: await listSyncRuns(db, limit) });
  });

  return r;
}
