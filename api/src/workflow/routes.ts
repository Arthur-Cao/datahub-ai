/**
 * /api/change-requests and /api/audit-logs (Phase 5b), /api/notifications (review queue count, ADR-039;
 * decisions on the user's own requests and their dismissal, ADR-042).
 * All routes need a session; the actor is always the
 * signed-in user (currentUser), never an ID from the request. State-changing routes take the request `version` the
 * client last saw (optimistic concurrency) and answer 409 if it is out of date.
 */
import { Router } from "express";
import { z } from "zod";
import { currentUser, requireJson, requirePermission, requireUser } from "../auth/middleware.js";
import type { Database } from "../db.js";
import { REQUEST_STATUSES } from "./stateMachine.js";
import type { SearchRefresher } from "./searchRefresher.js";
import {
  approveRequest, createRequest, editRequest, getNotifications, getRequest, listAudit, listRequests,
  markDecisionsSeen, rejectRequest, submitRequest, withdrawRequest,
} from "./service.js";

const IDENT = "[a-z_][a-z0-9_]*";
const TABLE_NAME = new RegExp(`^${IDENT}\\.${IDENT}\\.${IDENT}$`);
const COLUMN_NAME = new RegExp(`^${IDENT}\\.${IDENT}\\.${IDENT}\\.${IDENT}$`);
const comment = z.string().trim().max(2000);

const createBody = z.object({
  objectType: z.enum(["TABLE", "COLUMN"]),
  fullName: z.string().max(1023),
  proposed: z.unknown(),
  justification: comment.optional(),
  submit: z.boolean().optional(),
}).strict().refine((b) => (b.objectType === "TABLE" ? TABLE_NAME : COLUMN_NAME).test(b.fullName), {
  path: ["fullName"], message: "must be catalog.schema.table for a TABLE, catalog.schema.table.column for a COLUMN",
});

const versionOnly = z.object({ version: z.number().int().min(1) }).strict();
const editBody = z.object({ version: z.number().int().min(1), proposed: z.unknown().optional(),
                            justification: comment.nullable().optional() }).strict();
const approveBody = z.object({ version: z.number().int().min(1), comment: comment.optional() }).strict();
const rejectBody = z.object({ version: z.number().int().min(1), comment: comment.min(1, "a reason is required") }).strict();
const seenBody = z.object({ upTo: z.iso.datetime() }).strict();
const idParam = z.coerce.number().int().min(1).max(Number.MAX_SAFE_INTEGER);

const listQuery = z.object({
  scope: z.enum(["mine", "hod", "review", "all"]).default("mine"),
  status: z.enum(REQUEST_STATUSES).optional(),
  page: z.coerce.number().int().min(1).max(1000).default(1),
  pageSize: z.coerce.number().int().min(1).max(100).default(20),
}).strict();

const auditQuery = z.object({
  entityType: z.string().max(64).optional(),
  entityId: z.string().max(64).optional(),
  action: z.string().regex(/^[A-Z][A-Z_]{2,63}$/).optional(),
  limit: z.coerce.number().int().min(1).max(500).default(100),
}).strict();

export function workflowRouter(db: Database, refresher: SearchRefresher): Router {
  const r = Router();
  r.use(requireUser);

  r.get("/change-requests", async (req, res) => {
    res.json(await listRequests(db, currentUser(res), listQuery.parse(req.query)));
  });

  r.post("/change-requests", requirePermission("change-request:create"), requireJson, async (req, res) => {
    const body = createBody.parse(req.body);
    const id = await createRequest(db, currentUser(res), body);
    res.status(201).json(await getRequest(db, currentUser(res), id));
  });

  r.get("/change-requests/:id", async (req, res) => {
    res.json(await getRequest(db, currentUser(res), idParam.parse(req.params.id)));
  });

  r.patch("/change-requests/:id", requireJson, async (req, res) => {
    const id = idParam.parse(req.params.id);
    const { version, ...change } = editBody.parse(req.body);
    await editRequest(db, currentUser(res), id, version, change);
    res.json(await getRequest(db, currentUser(res), id));
  });

  r.post("/change-requests/:id/submit", requireJson, async (req, res) => {
    const id = idParam.parse(req.params.id);
    await submitRequest(db, currentUser(res), id, versionOnly.parse(req.body).version);
    res.json(await getRequest(db, currentUser(res), id));
  });

  r.post("/change-requests/:id/withdraw", requireJson, async (req, res) => {
    const id = idParam.parse(req.params.id);
    await withdrawRequest(db, currentUser(res), id, versionOnly.parse(req.body).version);
    res.json(await getRequest(db, currentUser(res), id));
  });

  r.post("/change-requests/:id/approve", requireJson, async (req, res) => {
    const id = idParam.parse(req.params.id);
    const { version, comment: c } = approveBody.parse(req.body);
    await approveRequest(db, currentUser(res), id, version, c || null);
    refresher.request();          // after COMMIT, outside the transaction (ADR-029)
    res.json(await getRequest(db, currentUser(res), id));
  });

  r.post("/change-requests/:id/reject", requireJson, async (req, res) => {
    const id = idParam.parse(req.params.id);
    const { version, comment: c } = rejectBody.parse(req.body);
    await rejectRequest(db, currentUser(res), id, version, c);
    res.json(await getRequest(db, currentUser(res), id));
  });

  // Polled by the UI (every 60 s and on focus). No parameters: the user comes only from the session.
  r.get("/notifications", async (req, res) => {
    z.object({}).strict().parse(req.query);
    res.json(await getNotifications(db, currentUser(res)));
  });

  // Dismiss the decisions shown (ADR-042). Strict body: only the newest timestamp displayed, never a user.
  r.post("/notifications/decisions/seen", requireJson, async (req, res) => {
    const { upTo } = seenBody.parse(req.body);
    res.json(await markDecisionsSeen(db, currentUser(res), upTo));
  });

  r.get("/audit-logs", requirePermission("audit:read"), async (req, res) => {
    res.json({ items: await listAudit(db, auditQuery.parse(req.query)) });
  });

  return r;
}
