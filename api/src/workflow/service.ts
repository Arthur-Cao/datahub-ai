/**
 * Change requests in PostgreSQL (ADR-029). Every action is ONE transaction that:
 *   1. locks the request row (SELECT ... FOR UPDATE), so concurrent actions on it run one after another;
 *   2. checks permission and state (stateMachine.decide) and the client's `version` (optimistic lock);
 *   3. writes the change, an approval_history row and an audit_logs row -- all or nothing.
 * Approval also locks the governed definition and refuses if it changed since the request was based on it.
 * Two stages (ADR-040): the requester's head of department, resolved from the HR hierarchy at submission and stored on
 * the request, approves first; a Data Governance Officer gives the final approval, which writes the definition.
 */
import type { DatabaseError } from "pg";
import type { Database, Queryable } from "../db.js";
import { HttpError } from "../errors.js";
import { audit } from "../auth/service.js";
import { type AuthUser, can, viewerFor } from "../viewer.js";
import { type Action, allowedActions, decide, type RequestState, type RequestStatus } from "./stateMachine.js";
import { type CurrentValues, type GovernedValues, normalizeProposal } from "./values.js";

export type ObjectType = "TABLE" | "COLUMN";

interface ObjectRow {
  catalog_name: string; schema_name: string; table_name: string; column_name: string | null; sync_status: string;
  definition_version: number | null; business_name: string | null; business_definition: string | null;
  data_domain: string | null; data_owner: string | null; sensitivity: string | null;
}

const OBJECT_SQL: Record<ObjectType, string> = {
  TABLE: `SELECT catalog_name, schema_name, table_name, NULL::text AS column_name, sync_status, definition_version,
                 business_name, business_definition, data_domain, data_owner, sensitivity
            FROM catalog_table_entries WHERE full_name = $1`,
  COLUMN: `SELECT catalog_name, schema_name, table_name, column_name, sync_status, definition_version,
                  business_name, business_definition, NULL::text AS data_domain, NULL::text AS data_owner, sensitivity
             FROM catalog_column_entries WHERE full_name = $1`,
};
const DEFINITIONS_TABLE: Record<ObjectType, string> = { TABLE: "table_definitions", COLUMN: "column_definitions" };

async function loadObject(tx: Queryable, type: ObjectType, fullName: string): Promise<ObjectRow> {
  const { rows: [obj] } = await tx.query<ObjectRow>(OBJECT_SQL[type], [fullName]);
  if (!obj) throw new HttpError(404, "NOT_FOUND", `${type.toLowerCase()} ${fullName} not found`);
  if (obj.sync_status === "ORPHANED") {
    throw new HttpError(409, "OBJECT_NOT_IN_UC", `${fullName} no longer exists in Unity Catalog`);
  }
  return obj;
}

function currentValues(type: ObjectType, o: ObjectRow): CurrentValues {
  if (o.definition_version === null) return null;
  const base = { businessName: o.business_name!, businessDefinition: o.business_definition!, sensitivity: o.sensitivity! };
  return type === "TABLE" ? { ...base, dataDomain: o.data_domain!, dataOwner: o.data_owner! } : base;
}

/** A user may only propose changes to objects they can fully see (ADR-028). */
function assertCanSee(actor: AuthUser, type: ObjectType, o: ObjectRow): void {
  if (type === "COLUMN" && o.sensitivity === "RESTRICTED" && !viewerFor(actor.role).canSeeRestricted) {
    throw new HttpError(403, "RESTRICTED_OBJECT", "you cannot propose changes to a column whose definition is hidden for your role");
  }
}

interface RequestRow {
  request_id: string; object_type: ObjectType; full_name: string; base_version: number | null;
  current_values: CurrentValues; proposed_values: GovernedValues; justification: string | null;
  status: RequestStatus; requester_id: string; reviewer_id: string | null; review_comment: string | null;
  external_ref: string | null; version: number; created_at: Date; updated_at: Date; submitted_at: Date | null;
  reviewed_at: Date | null; hod_user_id: string | null; hod_routing: HodRouting | null; hod_approved_at: Date | null;
  hod_comment: string | null;
}

export type HodRouting = "DEPARTMENT_HEAD" | "NEXT_HEAD_UP" | "TOP_OF_ORGANISATION";

const state = (r: RequestRow): RequestState =>
  ({ status: r.status, requesterId: r.requester_id, hodUserId: r.hod_user_id, hodApprovedAt: r.hod_approved_at });

/** May this user see the request? Its requester, its assigned head of department, and reviewers/auditors. */
const mayRead = (r: Pick<RequestRow, "requester_id" | "hod_user_id">, actor: AuthUser) =>
  r.requester_id === actor.userId || r.hod_user_id === actor.userId || mayReadAll(actor);

async function lockRequest(tx: Queryable, id: number): Promise<RequestRow> {
  const { rows: [r] } = await tx.query<RequestRow>("SELECT * FROM change_requests WHERE request_id = $1 FOR UPDATE", [id]);
  if (!r) throw new HttpError(404, "NOT_FOUND", `change request ${id} not found`);
  return r;
}

function check(action: Action, r: RequestRow, actor: AuthUser, version: number): { to: RequestStatus; stage?: "HOD" | "GOVERNANCE" } {
  // Same answer as GET for someone who may not see the request: it does not exist for them.
  if (!mayRead(r, actor)) throw new HttpError(404, "NOT_FOUND", `change request ${r.request_id} not found`);
  const d = decide(action, state(r), actor);
  if (!d.ok) throw new HttpError(d.status, d.code, d.message);
  if (r.version !== version) {
    throw new HttpError(409, "VERSION_CONFLICT", "the request was changed in the meantime; reload it and try again");
  }
  return d;
}

/**
 * The requester's head of department (ADR-040): walk up `reports_to` from the requester to the nearest employee who
 * is a department head. Fails closed (409) when HR has no record, no head is found, or the head cannot use the portal.
 * If that nearest head is the root of the hierarchy (the CEO, no portal account), the requester is at the top of the
 * organisation and the request goes straight to Data Governance.
 */
async function resolveHod(tx: Queryable, requesterId: string): Promise<{ hodUserId: string | null; routing: HodRouting }> {
  const { rows } = await tx.query<{ depth: number; user_id: string | null; is_department_head: boolean; is_root: boolean;
                                    is_active: boolean | null }>(
    `WITH RECURSIVE chain AS (
       SELECT employee_id, reports_to, is_department_head, user_id, 0 AS depth FROM hr_employees WHERE user_id = $1
       UNION ALL
       SELECT m.employee_id, m.reports_to, m.is_department_head, m.user_id, c.depth + 1
         FROM hr_employees m JOIN chain c ON m.employee_id = c.reports_to
        WHERE c.depth < 50
     )
     SELECT c.depth, c.user_id, c.is_department_head, c.reports_to IS NULL AS is_root, u.is_active
       FROM chain c LEFT JOIN users u ON u.user_id = c.user_id ORDER BY c.depth`, [requesterId]);
  const self = rows[0];
  if (!self) {
    throw new HttpError(409, "NO_HR_RECORD", "your HR record was not found, so your head of department is unknown; contact HR");
  }
  const head = rows.find((row) => row.depth > 0 && row.is_department_head);
  if (!head) throw new HttpError(409, "NO_HOD", "no head of department was found above you in the HR hierarchy; contact HR");
  if (head.is_root) return { hodUserId: null, routing: "TOP_OF_ORGANISATION" };
  if (!head.user_id || !head.is_active) {
    throw new HttpError(409, "HOD_UNAVAILABLE", "your head of department has no active portal account; contact HR");
  }
  return { hodUserId: head.user_id, routing: self.is_department_head ? "NEXT_HEAD_UP" : "DEPARTMENT_HEAD" };
}

async function history(tx: Queryable, id: number, from: RequestStatus | null, to: RequestStatus, actor: string | null,
                       comment: string | null = null): Promise<void> {
  await tx.query("INSERT INTO approval_history (request_id, from_status, to_status, actor_user_id, comment) " +
                 "VALUES ($1, $2, $3, $4, $5)", [id, from, to, actor, comment]);
}

const entity = (id: number) => ({ type: "CHANGE_REQUEST", id: String(id) });

/** Map constraint violations that mean "someone else got there first" to 409s. */
function conflict(e: unknown): never {
  const err = e as Partial<DatabaseError>;
  if (err.code === "23505" && err.constraint === "change_requests_one_pending_uidx") {
    throw new HttpError(409, "ALREADY_PENDING", "another request for this object is already waiting for approval");
  }
  if (err.code === "23505" && /_definitions_full_name_key$/.test(err.constraint ?? "")) {
    throw new HttpError(409, "STALE_REQUEST", "the definition was created in the meantime; the requester must edit the request");
  }
  throw e;
}

async function definitionVersion(tx: Queryable, type: ObjectType, fullName: string, lock: boolean): Promise<number | null> {
  const { rows: [d] } = await tx.query<{ version: number }>(
    `SELECT version FROM ${DEFINITIONS_TABLE[type]} WHERE full_name = $1${lock ? " FOR UPDATE" : ""}`, [fullName]);
  return d?.version ?? null;
}

async function submitLocked(tx: Queryable, r: RequestRow, actor: AuthUser): Promise<void> {
  const id = Number(r.request_id);
  if (await definitionVersion(tx, r.object_type, r.full_name, false) !== r.base_version) {
    throw new HttpError(409, "STALE_REQUEST", "the definition changed since this request was drafted; edit the draft to update it");
  }
  const { hodUserId, routing } = await resolveHod(tx, actor.userId);
  const to: RequestStatus = hodUserId ? "PENDING_HOD_APPROVAL" : "PENDING_APPROVAL";
  try {
    await tx.query(
      `UPDATE change_requests SET status = $2, hod_user_id = $3, hod_routing = $4, submitted_at = now(), updated_at = now(),
              version = version + 1 WHERE request_id = $1`, [id, to, hodUserId, routing]);
  } catch (e) {
    conflict(e);
  }
  await history(tx, id, r.status, to, actor.userId);
  await audit(tx, "CHANGE_REQUEST_SUBMITTED", actor.userId, entity(id), { fullName: r.full_name, hodUserId, routing });
  // Transactional outbox (ADR-041): the HOD's e-mail is queued exactly when the submission commits; the Python
  // `emails send` job delivers it. Only ids are stored -- the address and the text are produced when sending.
  if (hodUserId) {
    await tx.query(
      `INSERT INTO email_outbox (kind, change_request_id, recipient_user_id) VALUES ('HOD_APPROVAL_REQUESTED', $1, $2)`,
      [id, hodUserId]);
  }
}

export interface CreateInput {
  objectType: ObjectType; fullName: string; proposed: unknown; justification?: string; submit?: boolean;
}

export async function createRequest(db: Database, actor: AuthUser, input: CreateInput): Promise<number> {
  return db.transaction(async (tx) => {
    const obj = await loadObject(tx, input.objectType, input.fullName);
    assertCanSee(actor, input.objectType, obj);
    const current = currentValues(input.objectType, obj);
    const proposed = normalizeProposal(input.objectType, input.proposed, current);
    const { rows: [created] } = await tx.query<RequestRow>(
      `INSERT INTO change_requests (object_type, full_name, base_version, current_values, proposed_values,
                                    justification, requester_id)
       VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING *`,
      [input.objectType, input.fullName, obj.definition_version, JSON.stringify(current), JSON.stringify(proposed),
       input.justification ?? null, actor.userId]);
    const id = Number(created!.request_id);
    await history(tx, id, null, "DRAFT", actor.userId);
    await audit(tx, "CHANGE_REQUEST_CREATED", actor.userId, entity(id),
                { fullName: input.fullName, objectType: input.objectType });
    if (input.submit) await submitLocked(tx, created!, actor);
    return id;
  });
}

/** Edit a draft. The draft is re-based on the current definition, so a stale draft can be fixed by editing it. */
export async function editRequest(db: Database, actor: AuthUser, id: number, version: number,
                                  change: { proposed?: unknown; justification?: string | null }): Promise<void> {
  await db.transaction(async (tx) => {
    const r = await lockRequest(tx, id);
    check("edit", r, actor, version);
    const obj = await loadObject(tx, r.object_type, r.full_name);
    assertCanSee(actor, r.object_type, obj);
    const current = currentValues(r.object_type, obj);
    const proposed = normalizeProposal(r.object_type, change.proposed ?? r.proposed_values, current);
    await tx.query(
      `UPDATE change_requests SET base_version = $2, current_values = $3, proposed_values = $4, justification = $5,
              version = version + 1, updated_at = now() WHERE request_id = $1`,
      [id, obj.definition_version, JSON.stringify(current), JSON.stringify(proposed),
       change.justification === undefined ? r.justification : change.justification]);
    await audit(tx, "CHANGE_REQUEST_EDITED", actor.userId, entity(id), { fullName: r.full_name });
  });
}

export async function submitRequest(db: Database, actor: AuthUser, id: number, version: number): Promise<void> {
  await db.transaction(async (tx) => {
    const r = await lockRequest(tx, id);
    check("submit", r, actor, version);
    await submitLocked(tx, r, actor);
  });
}

export async function withdrawRequest(db: Database, actor: AuthUser, id: number, version: number): Promise<void> {
  await db.transaction(async (tx) => {
    const r = await lockRequest(tx, id);
    check("withdraw", r, actor, version);
    await tx.query("UPDATE change_requests SET status = 'WITHDRAWN', version = version + 1, updated_at = now() " +
                   "WHERE request_id = $1", [id]);
    await history(tx, id, r.status, "WITHDRAWN", actor.userId);
    await audit(tx, "CHANGE_REQUEST_WITHDRAWN", actor.userId, entity(id), { fullName: r.full_name });
  });
}

export async function rejectRequest(db: Database, actor: AuthUser, id: number, version: number,
                                    comment: string): Promise<void> {
  await db.transaction(async (tx) => {
    const r = await lockRequest(tx, id);
    const { stage } = check("reject", r, actor, version);
    await tx.query(
      `UPDATE change_requests SET status = 'REJECTED', reviewer_id = $2, review_comment = $3, reviewed_at = now(),
              version = version + 1, updated_at = now() WHERE request_id = $1`, [id, actor.userId, comment]);
    await history(tx, id, r.status, "REJECTED", actor.userId, comment);
    await audit(tx, "CHANGE_REQUEST_REJECTED", actor.userId, entity(id), { fullName: r.full_name, comment, stage });
  });
}

/**
 * Transactional outbox (ADR-030): the publish job is written in the approval transaction, so an approved definition
 * always has a job and a rolled-back approval never leaves one. An older pending job for the same object is
 * superseded first -- only the newest version needs publishing. (If the batch job is publishing that older job right
 * now, this UPDATE waits for its row lock; afterwards the row is no longer PENDING and is left alone.)
 */
async function enqueuePublish(tx: Queryable, type: ObjectType, fullName: string, definitionVersion: number,
                              requestId: number): Promise<number> {
  await tx.query(
    `UPDATE metadata_publish_jobs SET status = 'SUPERSEDED', updated_at = now(), finished_at = now()
      WHERE object_type = $1 AND full_name = $2 AND status = 'PENDING'`, [type, fullName]);
  const { rows: [job] } = await tx.query<{ job_id: string }>(
    `INSERT INTO metadata_publish_jobs (object_type, full_name, definition_version, change_request_id)
     VALUES ($1, $2, $3, $4) RETURNING job_id`, [type, fullName, definitionVersion, requestId]);
  return Number(job!.job_id);
}

/**
 * Approve: the proposal becomes the governed definition, in the same transaction as the status change.
 * The definition row is locked and must still have the version the request was based on.
 */
export async function approveRequest(db: Database, actor: AuthUser, id: number, version: number,
                                     comment: string | null): Promise<{ definitionVersion: number | null }> {
  return db.transaction(async (tx) => {
    const r = await lockRequest(tx, id);
    const { stage } = check("approve", r, actor, version);
    if (stage === "HOD") {
      // First stage: the HOD endorses the proposal; the definition changes only at the final (governance) approval.
      await tx.query(
        `UPDATE change_requests SET status = 'PENDING_APPROVAL', hod_approved_at = now(), hod_comment = $2,
                version = version + 1, updated_at = now() WHERE request_id = $1`, [id, comment]);
      await history(tx, id, r.status, "PENDING_APPROVAL", actor.userId, comment);
      await audit(tx, "CHANGE_REQUEST_HOD_APPROVED", actor.userId, entity(id), { fullName: r.full_name, comment });
      return { definitionVersion: null };
    }
    const table = DEFINITIONS_TABLE[r.object_type];
    const currentVersion = await definitionVersion(tx, r.object_type, r.full_name, true);
    if (currentVersion !== r.base_version) {
      throw new HttpError(409, "STALE_REQUEST",
        "the definition changed after this request was submitted; reject it so the requester can propose again");
    }
    const p = r.proposed_values;
    let newVersion: number;
    try {
      if (currentVersion === null) {
        const obj = await loadObject(tx, r.object_type, r.full_name);
        const res = r.object_type === "TABLE"
          ? await tx.query<{ version: number }>(
            `INSERT INTO table_definitions (full_name, catalog_name, schema_name, table_name, business_name,
               business_definition, data_domain, data_owner, sensitivity, source, last_change_request_id)
             VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, 'UI', $10) RETURNING version`,
            [r.full_name, obj.catalog_name, obj.schema_name, obj.table_name, p.businessName, p.businessDefinition,
             p.dataDomain, p.dataOwner, p.sensitivity, id])
          : await tx.query<{ version: number }>(
            `INSERT INTO column_definitions (full_name, catalog_name, schema_name, table_name, column_name,
               business_name, business_definition, sensitivity, source, last_change_request_id)
             VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 'UI', $9) RETURNING version`,
            [r.full_name, obj.catalog_name, obj.schema_name, obj.table_name, obj.column_name, p.businessName,
             p.businessDefinition, p.sensitivity, id]);
        newVersion = res.rows[0]!.version;
      } else {
        const res = r.object_type === "TABLE"
          ? await tx.query<{ version: number }>(
            `UPDATE ${table} SET business_name = $2, business_definition = $3, data_domain = $4, data_owner = $5,
                    sensitivity = $6, source = 'UI', version = version + 1, updated_at = now(),
                    last_change_request_id = $7
              WHERE full_name = $1 RETURNING version`,
            [r.full_name, p.businessName, p.businessDefinition, p.dataDomain, p.dataOwner, p.sensitivity, id])
          : await tx.query<{ version: number }>(
            `UPDATE ${table} SET business_name = $2, business_definition = $3, sensitivity = $4, source = 'UI',
                    version = version + 1, updated_at = now(), last_change_request_id = $5
              WHERE full_name = $1 RETURNING version`,
            [r.full_name, p.businessName, p.businessDefinition, p.sensitivity, id]);
        newVersion = res.rows[0]!.version;
      }
    } catch (e) {
      conflict(e);
    }
    await tx.query(
      `UPDATE change_requests SET status = 'APPROVED', reviewer_id = $2, review_comment = $3, reviewed_at = now(),
              version = version + 1, updated_at = now() WHERE request_id = $1`, [id, actor.userId, comment]);
    await history(tx, id, r.status, "APPROVED", actor.userId, comment);
    const jobId = await enqueuePublish(tx, r.object_type, r.full_name, newVersion, id);
    await audit(tx, "CHANGE_REQUEST_APPROVED", actor.userId, entity(id), {
      fullName: r.full_name, objectType: r.object_type, before: r.current_values, after: p,
      definitionVersion: newVersion, comment, publishJobId: jobId,
    });
    return { definitionVersion: newVersion };
  });
}

// ---------------------------------------------------------------- reads

export type EmailStatus = "PENDING" | "SENDING" | "SENT" | "FAILED" | "SKIPPED";

export interface RequestView {
  requestId: number; objectType: ObjectType; fullName: string; status: RequestStatus; version: number;
  baseVersion: number | null; currentValues: CurrentValues; proposedValues: GovernedValues;
  definitionRestricted: boolean; justification: string | null; requester: string; requesterId: string;
  reviewer: string | null; reviewComment: string | null; externalRef: string | null; createdAt: Date;
  submittedAt: Date | null; reviewedAt: Date | null; allowedActions: Action[];
  /** The head-of-department stage (ADR-040): who, how they were found, and their decision. */
  hod: { username: string | null; routing: HodRouting | null; approvedAt: Date | null; comment: string | null;
         /** The e-mail that asked the HOD to approve (ADR-041): status only, never the address. */
         email: { status: EmailStatus; sentAt: Date | null } | null };
  /** The latest publish job created by this request's approval, if any (ADR-030). */
  publishJob: { jobId: number; status: string; definitionVersion: number; attempts: number; lastError: string | null;
                createdAt: Date; finishedAt: Date | null } | null;
  history: Array<{ fromStatus: string | null; toStatus: string; actor: string | null; comment: string | null;
                   occurredAt: Date }>;
}

const mayReadAll = (actor: AuthUser) => can(actor.role, "change-request:review") || can(actor.role, "audit:read");

/** Hide RESTRICTED column definitions from roles that may not read them (ADR-009), except the requester's own text. */
function mask(r: RequestRow, actor: AuthUser): Pick<RequestView, "currentValues" | "proposedValues" | "definitionRestricted"> {
  const hidden = r.object_type === "COLUMN" && !viewerFor(actor.role).canSeeRestricted
    && (r.current_values?.sensitivity === "RESTRICTED"
        || (r.proposed_values.sensitivity === "RESTRICTED" && r.requester_id !== actor.userId));
  if (!hidden) return { currentValues: r.current_values, proposedValues: r.proposed_values, definitionRestricted: false };
  const strip = <T extends { businessDefinition: string } | null>(v: T) => (v ? { ...v, businessDefinition: null } : v);
  return { currentValues: strip(r.current_values) as CurrentValues, proposedValues: strip(r.proposed_values) as unknown as GovernedValues,
           definitionRestricted: true };
}

export async function getRequest(db: Queryable, actor: AuthUser, id: number): Promise<RequestView> {
  const { rows: [r] } = await db.query<RequestRow & { requester: string; reviewer: string | null; hod: string | null }>(
    `SELECT r.*, ru.username AS requester, rv.username AS reviewer, hu.username AS hod
       FROM change_requests r JOIN users ru ON ru.user_id = r.requester_id
       LEFT JOIN users rv ON rv.user_id = r.reviewer_id
       LEFT JOIN users hu ON hu.user_id = r.hod_user_id
      WHERE r.request_id = $1`, [id]);
  // Not the requester, its HOD or a reviewer/auditor: answer as if it did not exist.
  if (!r || !mayRead(r, actor)) {
    throw new HttpError(404, "NOT_FOUND", `change request ${id} not found`);
  }
  const { rows: hist } = await db.query<RequestView["history"][number]>(
    `SELECT h.from_status AS "fromStatus", h.to_status AS "toStatus", u.username AS actor, h.comment,
            h.occurred_at AS "occurredAt"
       FROM approval_history h LEFT JOIN users u ON u.user_id = h.actor_user_id
      WHERE h.request_id = $1 ORDER BY h.history_id`, [id]);
  const { rows: [job] } = await db.query<NonNullable<RequestView["publishJob"]>>(
    `SELECT job_id::float8 AS "jobId", status, definition_version AS "definitionVersion", attempts,
            last_error AS "lastError", created_at AS "createdAt", finished_at AS "finishedAt"
       FROM metadata_publish_jobs WHERE change_request_id = $1 ORDER BY job_id DESC LIMIT 1`, [id]);
  const { rows: [email] } = await db.query<{ status: EmailStatus; sentAt: Date | null }>(
    `SELECT status, CASE WHEN status = 'SENT' THEN finished_at END AS "sentAt"
       FROM email_outbox WHERE change_request_id = $1 AND kind = 'HOD_APPROVAL_REQUESTED'`, [id]);
  return {
    requestId: Number(r.request_id), objectType: r.object_type, fullName: r.full_name, status: r.status,
    version: r.version, baseVersion: r.base_version, ...mask(r, actor), justification: r.justification,
    requester: r.requester, requesterId: r.requester_id, reviewer: r.reviewer, reviewComment: r.review_comment,
    externalRef: r.external_ref, createdAt: r.created_at, submittedAt: r.submitted_at, reviewedAt: r.reviewed_at,
    allowedActions: allowedActions(state(r), actor),
    hod: { username: r.hod, routing: r.hod_routing, approvedAt: r.hod_approved_at, comment: r.hod_comment,
           email: email ?? null },
    publishJob: job ?? null, history: hist,
  };
}

/** mine: my requests; hod: waiting for me as head of department; review: the governance queue; all: everything. */
export type ListScope = "mine" | "hod" | "review" | "all";

export interface RequestSummary {
  requestId: number; objectType: ObjectType; fullName: string; status: RequestStatus; version: number;
  requester: string; reviewer: string | null; hod: string | null; createdAt: Date; submittedAt: Date | null;
  reviewedAt: Date | null;
}

export async function listRequests(db: Queryable, actor: AuthUser,
                                   p: { scope: ListScope; status?: RequestStatus; page: number; pageSize: number }) {
  if (p.scope === "review" && !can(actor.role, "change-request:review")) {
    throw new HttpError(403, "FORBIDDEN", "only a Data Governance Officer can see the review queue");
  }
  if (p.scope === "all" && !mayReadAll(actor)) throw new HttpError(403, "FORBIDDEN", "your role cannot list all requests");
  const values: unknown[] = [];
  const add = (v: unknown) => { values.push(v); return `$${values.length}`; };
  const where: string[] = [];
  if (p.scope === "mine") where.push(`r.requester_id = ${add(actor.userId)}`);
  if (p.scope === "hod") where.push(`r.hod_user_id = ${add(actor.userId)}`);      // anyone: the right comes from HR
  const status = p.status ?? (p.scope === "review" ? "PENDING_APPROVAL" : p.scope === "hod" ? "PENDING_HOD_APPROVAL" : undefined);
  if (status) where.push(`r.status = ${add(status)}`);
  const whereSql = where.length ? `WHERE ${where.join(" AND ")}` : "";
  // The review queue is first-in, first-out; other lists show the newest first.
  const order = p.scope === "review" || p.scope === "hod" ? "r.submitted_at ASC NULLS LAST, r.request_id"
                                     : "coalesce(r.submitted_at, r.created_at) DESC, r.request_id DESC";
  const countValues = [...values];
  const page = await db.query<RequestSummary>(
    `SELECT r.request_id::float8 AS "requestId", r.object_type AS "objectType", r.full_name AS "fullName", r.status,
            r.version, ru.username AS requester, rv.username AS reviewer, hu.username AS hod,
            r.created_at AS "createdAt", r.submitted_at AS "submittedAt", r.reviewed_at AS "reviewedAt"
       FROM change_requests r JOIN users ru ON ru.user_id = r.requester_id
       LEFT JOIN users rv ON rv.user_id = r.reviewer_id
       LEFT JOIN users hu ON hu.user_id = r.hod_user_id
       ${whereSql} ORDER BY ${order} LIMIT ${add(p.pageSize)} OFFSET ${add((p.page - 1) * p.pageSize)}`, values);
  const count = await db.query<{ n: number }>(`SELECT count(*)::int AS n FROM change_requests r ${whereSql}`, countValues);
  return { items: page.rows, total: count.rows[0]?.n ?? 0, page: p.page, pageSize: p.pageSize };
}

/**
 * Notifications are derived, not stored (ADR-039): what the signed-in user can act on right now.
 *   hodQueue    -- requests waiting for this user as head of department (ADR-040); any role, 0 when none;
 *   reviewQueue -- for a Data Governance Officer, requests at the governance stage they may decide: not their own,
 *                  and not those they approved as HOD. Other roles: null, so every page can call this without a 403;
 *   decisions   -- decisions on the user's own requests not dismissed yet (ADR-042); any role.
 */
export async function getNotifications(db: Queryable, actor: AuthUser) {
  type Queue = { pending: number; oldestSubmittedAt: Date | null };
  const { rows: [hod] } = await db.query<Queue>(
    `SELECT count(*)::int AS pending, min(submitted_at) AS "oldestSubmittedAt"
       FROM change_requests WHERE status = 'PENDING_HOD_APPROVAL' AND hod_user_id = $1`, [actor.userId]);
  const hodQueue = { pending: hod?.pending ?? 0, oldestSubmittedAt: hod?.oldestSubmittedAt ?? null };
  const decisions = await getDecisions(db, actor);
  if (!can(actor.role, "change-request:review")) return { hodQueue, decisions, reviewQueue: null };
  const { rows: [r] } = await db.query<Queue>(
    `SELECT count(*)::int AS pending, min(submitted_at) AS "oldestSubmittedAt"
       FROM change_requests
      WHERE status = 'PENDING_APPROVAL' AND requester_id <> $1 AND hod_user_id IS DISTINCT FROM $1`, [actor.userId]);
  return { hodQueue, decisions,
           reviewQueue: { pending: r?.pending ?? 0, oldestSubmittedAt: r?.oldestSubmittedAt ?? null } };
}

export interface DecisionItem {
  requestId: number; objectType: ObjectType; fullName: string; outcome: "APPROVED" | "REJECTED";
  stage: "HOD" | "GOVERNANCE"; decidedAt: string;
}
export interface Decisions { unseen: number; latestDecidedAt: string | null; items: DecisionItem[] }

/** Timestamps as ISO-8601 with microseconds: the client echoes latestDecidedAt back, and a millisecond Date would
 *  round it down, so the newest decision would never count as seen. */
const ISO_US = `'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'`;
const iso = (col: string) => `to_char(${col} AT TIME ZONE 'UTC', ${ISO_US})`;
const MAX_DECISION_ITEMS = 5;

/**
 * Decisions on the signed-in user's own requests that they have not dismissed yet (ADR-042): any request decided
 * (approved -- also once it is publishing or published -- or rejected, by the HOD or by Data Governance) after the
 * user's read cursor users.decisions_seen_at. Derived on every call like the queues; one statement, so the count, the
 * newest timestamp and the items come from the same snapshot. No comment and no definition text: the request page
 * shows those to whoever may read them.
 */
async function getDecisions(db: Queryable, actor: AuthUser): Promise<Decisions> {
  const { rows: [d] } = await db.query<Decisions>(
    `WITH unseen AS (
       SELECT r.request_id, r.object_type, r.full_name, r.reviewed_at,
              CASE WHEN r.status = 'REJECTED' THEN 'REJECTED' ELSE 'APPROVED' END AS outcome,
              CASE WHEN r.status = 'REJECTED' AND r.reviewer_id = r.hod_user_id AND r.hod_approved_at IS NULL
                   THEN 'HOD' ELSE 'GOVERNANCE' END AS stage
         FROM change_requests r JOIN users u ON u.user_id = r.requester_id
        WHERE r.requester_id = $1
          AND r.status IN ('APPROVED', 'REJECTED', 'PUBLISHING', 'PUBLISHED', 'PUBLISH_FAILED')
          AND r.reviewed_at > coalesce(u.decisions_seen_at, '-infinity'::timestamptz))
     SELECT (SELECT count(*)::int FROM unseen) AS unseen,
            (SELECT ${iso("max(reviewed_at)")} FROM unseen) AS "latestDecidedAt",
            (SELECT coalesce(json_agg(json_build_object(
                      'requestId', request_id, 'objectType', object_type, 'fullName', full_name, 'outcome', outcome,
                      'stage', stage, 'decidedAt', ${iso("reviewed_at")}) ORDER BY reviewed_at DESC, request_id DESC),
                    '[]'::json)
               FROM (SELECT * FROM unseen ORDER BY reviewed_at DESC, request_id DESC LIMIT ${MAX_DECISION_ITEMS}) top
            ) AS items`, [actor.userId]);
  return d ?? { unseen: 0, latestDecidedAt: null, items: [] };
}

/**
 * Dismiss the decisions shown up to `upTo` (the latestDecidedAt the client displayed): the cursor moves forward only,
 * and never past now(). Using the displayed timestamp, not now(), keeps a decision that arrives between display and
 * click unseen. Only the signed-in user's own cursor can change: the user comes from the session.
 */
export async function markDecisionsSeen(db: Queryable, actor: AuthUser, upTo: string): Promise<Decisions> {
  await db.query(
    `UPDATE users SET decisions_seen_at = GREATEST(coalesce(decisions_seen_at, '-infinity'::timestamptz),
                                                   LEAST($2::timestamptz, now()))
      WHERE user_id = $1`, [actor.userId, upTo]);
  return getDecisions(db, actor);
}

export async function listAudit(db: Queryable, p: { entityType?: string; entityId?: string; action?: string; limit: number }) {
  const { rows } = await db.query(
    `SELECT a.audit_id::float8 AS "auditId", a.occurred_at AS "occurredAt", a.action, a.entity_type AS "entityType",
            a.entity_id AS "entityId", a.details, u.username AS actor
       FROM audit_logs a LEFT JOIN users u ON u.user_id = a.actor_user_id
      WHERE ($1::text IS NULL OR a.entity_type = $1) AND ($2::text IS NULL OR a.entity_id = $2)
        AND ($3::text IS NULL OR a.action = $3)
      ORDER BY a.audit_id DESC LIMIT $4`,
    [p.entityType ?? null, p.entityId ?? null, p.action ?? null, p.limit]);
  return rows;
}
