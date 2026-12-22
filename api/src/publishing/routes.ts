/**
 * /api/publish-jobs (Phase 5c, ADR-030): the queue that publishes approved definitions to Unity Catalog.
 * The API only lists jobs and re-queues FAILED ones; the Python batch job (`publish-approved`) does the publishing.
 */
import { Router } from "express";
import type { DatabaseError } from "pg";
import { z } from "zod";
import { currentUser, requireJson, requirePermission, requireUser } from "../auth/middleware.js";
import { audit } from "../auth/service.js";
import type { Database, Queryable } from "../db.js";
import { HttpError } from "../errors.js";
import { type AuthUser, viewerFor } from "../viewer.js";
import type { SearchRefresher } from "../workflow/searchRefresher.js";

export const JOB_STATUSES = ["PENDING", "PUBLISHED", "SKIPPED_UNCHANGED", "SUPERSEDED", "FAILED"] as const;

const listQuery = z.object({
  status: z.enum(JOB_STATUSES).optional(),
  page: z.coerce.number().int().min(1).max(1000).default(1),
  pageSize: z.coerce.number().int().min(1).max(100).default(25),
}).strict();
const retryBody = z.object({}).strict();
const idParam = z.coerce.number().int().min(1).max(Number.MAX_SAFE_INTEGER);

export interface PublishJobView {
  jobId: number; objectType: "TABLE" | "COLUMN"; fullName: string; definitionVersion: number; status: string;
  attempts: number; nextAttemptAt: Date; lastError: string | null; previousComment: string | null;
  requestId: number | null; createdAt: Date; finishedAt: Date | null;
}

export async function listJobs(db: Queryable, actor: AuthUser,
                               p: { status?: string; page: number; pageSize: number }) {
  const { rows: items } = await db.query<PublishJobView>(
    `SELECT job_id::float8 AS "jobId", object_type AS "objectType", full_name AS "fullName",
            definition_version AS "definitionVersion", status, attempts, next_attempt_at AS "nextAttemptAt",
            last_error AS "lastError", previous_comment AS "previousComment",
            change_request_id::float8 AS "requestId", created_at AS "createdAt", finished_at AS "finishedAt"
       FROM metadata_publish_jobs WHERE ($1::text IS NULL OR status = $1)
      ORDER BY job_id DESC LIMIT $2 OFFSET $3`, [p.status ?? null, p.pageSize, (p.page - 1) * p.pageSize]);
  // A replaced UC comment may be a RESTRICTED column definition: only roles that may read those see it (ADR-009).
  if (!viewerFor(actor.role).canSeeRestricted) for (const j of items) j.previousComment = null;
  const { rows: counts } = await db.query<{ status: string; n: number }>(
    "SELECT status, count(*)::int AS n FROM metadata_publish_jobs GROUP BY status");
  const byStatus = Object.fromEntries(JOB_STATUSES.map((s) => [s, 0])) as Record<string, number>;
  for (const c of counts) byStatus[c.status] = c.n;
  const total = p.status ? byStatus[p.status]! : Object.values(byStatus).reduce((a, b) => a + b, 0);
  return { items, total, page: p.page, pageSize: p.pageSize, counts: byStatus };
}

/** FAILED -> PENDING (due now, attempts reset); the linked request goes back from PUBLISH_FAILED to APPROVED. */
export async function retryJob(db: Database, actor: AuthUser, id: number): Promise<void> {
  await db.transaction(async (tx) => {
    const { rows: [job] } = await tx.query<{ status: string; full_name: string; change_request_id: string | null }>(
      "SELECT status, full_name, change_request_id FROM metadata_publish_jobs WHERE job_id = $1 FOR UPDATE", [id]);
    if (!job) throw new HttpError(404, "NOT_FOUND", `publish job ${id} not found`);
    if (job.status !== "FAILED") throw new HttpError(409, "INVALID_STATE", `cannot retry a job that is ${job.status}`);
    try {
      await tx.query(
        `UPDATE metadata_publish_jobs SET status = 'PENDING', attempts = 0, next_attempt_at = now(), updated_at = now(),
                finished_at = NULL WHERE job_id = $1`, [id]);
    } catch (e) {
      const err = e as Partial<DatabaseError>;
      if (err.code === "23505" && err.constraint === "metadata_publish_jobs_one_pending_uidx") {
        throw new HttpError(409, "ALREADY_QUEUED", "a newer publish job for this object is already queued");
      }
      throw e;
    }
    const requestId = job.change_request_id === null ? null : Number(job.change_request_id);
    if (requestId !== null) {
      const { rowCount } = await tx.query(
        `UPDATE change_requests SET status = 'APPROVED', version = version + 1, updated_at = now()
          WHERE request_id = $1 AND status = 'PUBLISH_FAILED'`, [requestId]);
      if (rowCount) {
        await tx.query("INSERT INTO approval_history (request_id, from_status, to_status, actor_user_id, comment) " +
                       "VALUES ($1, 'PUBLISH_FAILED', 'APPROVED', $2, $3)", [requestId, actor.userId, "publishing retried"]);
      }
    }
    await audit(tx, "PUBLISH_RETRY_REQUESTED", actor.userId, { type: "PUBLISH_JOB", id: String(id) },
                { fullName: job.full_name, changeRequestId: requestId });
  });
}

export function publishingRouter(db: Database, refresher: SearchRefresher): Router {
  const r = Router();
  r.use("/publish-jobs", requireUser);

  r.get("/publish-jobs", requirePermission("audit:read"), async (req, res) => {
    res.json(await listJobs(db, currentUser(res), listQuery.parse(req.query)));
  });

  r.post("/publish-jobs/:id/retry", requirePermission("publish:retry"), requireJson, async (req, res) => {
    const id = idParam.parse(req.params.id);
    retryBody.parse(req.body);
    await retryJob(db, currentUser(res), id);
    refresher.request();          // the object shows PENDING_PUBLISH again
    res.json({ jobId: id, status: "PENDING" });
  });

  return r;
}
