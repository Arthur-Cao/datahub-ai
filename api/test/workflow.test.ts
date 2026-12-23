/**
 * Change-request workflow (Phase 5b): permissions, separation of duties, state machine, optimistic concurrency,
 * concurrent approvals, stale proposals, definition writes, history, audit and the review notification count. Runs after the read-only catalog
 * tests (it changes governed definitions); each test uses its own objects.
 */
import request from "supertest";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { createApp } from "../src/app.js";
import type { Database } from "../src/db.js";
import { SearchRefresher } from "../src/workflow/searchRefresher.js";
import { ownerDb, signedIn, testDb, USERS } from "./helpers.js";

type Agent = Awaited<ReturnType<typeof signedIn>>;
let db: Database;
let owner: Database;
let refresher: SearchRefresher;
let app: ReturnType<typeof createApp>;
let business: Agent, business2: Agent, engineer: Agent, governance: Agent, governance2: Agent, admin: Agent;

beforeAll(async () => {
  db = testDb();
  owner = ownerDb();
  refresher = new SearchRefresher(db, () => {});
  app = createApp({ db, log: () => {}, refresher });
  [business, business2, engineer, governance, governance2, admin] = await Promise.all([
    signedIn(app, USERS.business), signedIn(app, USERS.spare), signedIn(app, USERS.engineer),
    signedIn(app, USERS.governance), signedIn(app, "janet.williams"), signedIn(app, USERS.admin),
  ]);
});
afterAll(async () => {
  await refresher.idle();
  await db.end();
  await owner.end();
});

const FS = "ecommerce_dev.finance.financial_summary";
const col = (name: string) => `${FS}.${name}`;

async function definition(fullName: string, table = "column_definitions") {
  const { rows: [d] } = await owner.query<{ business_name: string; business_definition: string; sensitivity: string;
                                            version: number; source: string; last_change_request_id: string | null }>(
    `SELECT business_name, business_definition, sensitivity, version, source, last_change_request_id
       FROM ${table} WHERE full_name = $1`, [fullName]);
  return d;
}

/** A complete column proposal: the current values with a new definition. */
async function proposal(fullName: string, definitionText: string) {
  const d = (await definition(fullName))!;
  return { businessName: d.business_name, businessDefinition: definitionText, sensitivity: d.sensitivity };
}

async function create(agent: Agent, fullName: string, text: string, extra: Record<string, unknown> = {}) {
  const res = await agent.post("/api/change-requests")
    .send({ objectType: "COLUMN", fullName, proposed: await proposal(fullName, text), ...extra });
  expect(res.status, JSON.stringify(res.body)).toBe(201);
  return res.body as { requestId: number; version: number; status: string; allowedActions: string[] };
}

const act = (agent: Agent, id: number, action: string, body: Record<string, unknown>) =>
  agent.post(`/api/change-requests/${id}/${action}`).send(body);

async function auditActions(id: number) {
  const { rows } = await owner.query<{ action: string; actor_user_id: string | null }>(
    "SELECT action, actor_user_id FROM audit_logs WHERE entity_type = 'CHANGE_REQUEST' AND entity_id = $1 ORDER BY audit_id",
    [String(id)]);
  return rows.map((r) => `${r.action}:${r.actor_user_id}`);
}

describe("creating requests", () => {
  it("creates a draft based on the current definition", async () => {
    const r = await create(business, col("fiscal_year"), "Fiscal year of the reporting period, e.g. 2026.");
    expect(r).toMatchObject({ status: "DRAFT", version: 1, requester: USERS.business, baseVersion: 1 });
    expect(r.allowedActions).toEqual(["edit", "submit", "withdraw"]);
    expect((r as unknown as { currentValues: { businessDefinition: string } }).currentValues.businessDefinition)
      .toBe((await definition(col("fiscal_year")))!.business_definition);
  });

  it.each([
    ["an empty definition", { businessDefinition: "  " }, 400],
    ["an unknown field", { owner: "me" }, 400],
    ["a control character", { businessDefinition: "bad\u0000text" }, 400],
    ["an unknown sensitivity", { sensitivity: "SECRET" }, 400],
  ])("rejects %s", async (_label, change, status) => {
    const base = await proposal(col("fiscal_month"), "Month 1-12 of the fiscal year.");
    const res = await business.post("/api/change-requests")
      .send({ objectType: "COLUMN", fullName: col("fiscal_month"), proposed: { ...base, ...change } });
    expect(res.status).toBe(status);
    expect(res.body.error.code).toBe("INVALID_REQUEST");
  });

  it("rejects a proposal that changes nothing, a derived table sensitivity, and unknown or malformed objects", async () => {
    const same = await business.post("/api/change-requests").send({
      objectType: "COLUMN", fullName: col("fiscal_month"),
      proposed: await proposal(col("fiscal_month"), (await definition(col("fiscal_month")))!.business_definition) });
    expect([same.status, same.body.error.code]).toEqual([400, "NO_CHANGES"]);

    const t = (await definition(FS, "table_definitions"))!;
    const derived = await business.post("/api/change-requests").send({ objectType: "TABLE", fullName: FS, proposed: {
      businessName: t.business_name, businessDefinition: "New text.", dataDomain: "Finance", dataOwner: "Finance Team",
      sensitivity: "PUBLIC" } });
    expect([derived.status, derived.body.error.code]).toEqual([400, "DERIVED_FIELD"]);

    const unknown = await business.post("/api/change-requests")
      .send({ objectType: "COLUMN", fullName: col("nope"), proposed: await proposal(col("fiscal_month"), "x y z") });
    expect(unknown.status).toBe(404);
    const malformed = await business.post("/api/change-requests")
      .send({ objectType: "COLUMN", fullName: FS, proposed: {} });
    expect(malformed.status).toBe(400);
  });

  it("does not let a Business User propose changes to a RESTRICTED column, but a Data Engineer can", async () => {
    const restricted = "ecommerce_dev.customer.customer_info.email_address";
    const asBusiness = await business.post("/api/change-requests")
      .send({ objectType: "COLUMN", fullName: restricted, proposed: await proposal(restricted, "Email address.") });
    expect([asBusiness.status, asBusiness.body.error.code]).toEqual([403, "RESTRICTED_OBJECT"]);
    await create(engineer, restricted, "Customer's primary email address (PII).");
  });
});

describe("approval (separation of duties)", () => {
  it("lets only a Data Governance Officer approve, and writes the definition, history and audit", async () => {
    const target = col("currency_code");
    const before = (await definition(target))!;
    const r = await create(business, target, "ISO 4217 code of the reporting currency, e.g. EUR.", { submit: true });
    expect(r.status).toBe("PENDING_APPROVAL");
    expect(r.version).toBe(2);

    // The requester (a Business User) and an Administrator can see the request but not approve it;
    // a Data Engineer cannot even see someone else's request.
    for (const [agent, expected] of [[business, [403, "FORBIDDEN"]], [admin, [403, "FORBIDDEN"]],
                                     [engineer, [404, "NOT_FOUND"]]] as const) {
      const res = await act(agent, r.requestId, "approve", { version: r.version });
      expect([res.status, res.body.error.code]).toEqual(expected);
    }

    const outdated = await act(governance, r.requestId, "approve", { version: 1 });
    expect([outdated.status, outdated.body.error.code]).toEqual([409, "VERSION_CONFLICT"]);

    const ok = await act(governance, r.requestId, "approve", { version: r.version, comment: "Clearer." });
    expect(ok.status).toBe(200);
    expect(ok.body).toMatchObject({ status: "APPROVED", reviewer: USERS.governance, reviewComment: "Clearer.",
                                    allowedActions: [] });
    expect(ok.body.history.map((h: { toStatus: string }) => h.toStatus)).toEqual(["DRAFT", "PENDING_APPROVAL", "APPROVED"]);

    const after = (await definition(target))!;
    expect(after).toMatchObject({ business_definition: "ISO 4217 code of the reporting currency, e.g. EUR.",
                                  version: before.version + 1, source: "UI",
                                  last_change_request_id: String(r.requestId) });
    expect(await auditActions(r.requestId)).toEqual([
      "CHANGE_REQUEST_CREATED:U003", "CHANGE_REQUEST_SUBMITTED:U003", "CHANGE_REQUEST_APPROVED:U010"]);

    // The approval queued a publish job in the same transaction (outbox, ADR-030).
    expect(ok.body.publishJob).toMatchObject({ status: "PENDING", definitionVersion: after.version, attempts: 0 });

    // After the background refresh, the catalog shows the new definition -- PENDING_PUBLISH until the batch job runs.
    await refresher.idle();
    const detail = await business.get(`/api/tables/${FS}`);
    const c = detail.body.columns.find((x: { fullName: string }) => x.fullName === target);
    expect(c).toMatchObject({ businessDefinition: after.business_definition, syncStatus: "PENDING_PUBLISH",
                              definitionVersion: after.version });
  });

  it("never lets a reviewer approve their own request -- in the API and in the database", async () => {
    const r = await create(governance, col("sales_channel"), "Channel of the sale: WEB, APP or STORE.", { submit: true });
    const self = await act(governance, r.requestId, "approve", { version: r.version });
    expect([self.status, self.body.error.code]).toEqual([403, "SELF_REVIEW"]);
    expect(self.body.allowedActions).toBeUndefined();
    const detail = await governance.get(`/api/change-requests/${r.requestId}`);
    expect(detail.body.allowedActions).toEqual(["withdraw"]);
    await expect(owner.query(
      "UPDATE change_requests SET status = 'APPROVED', reviewer_id = requester_id, reviewed_at = now() WHERE request_id = $1",
      [r.requestId])).rejects.toThrow(/change_requests_no_self_review/);
  });

  it("approves exactly once when two reviewers click at the same time", async () => {
    const target = col("business_unit");
    const before = (await definition(target))!;
    const r = await create(business, target, "Business unit that owns the revenue line.", { submit: true });
    const results = await Promise.all([
      act(governance, r.requestId, "approve", { version: r.version }),
      act(governance2, r.requestId, "approve", { version: r.version }),
    ]);
    expect(results.map((x) => x.status).sort()).toEqual([200, 409]);
    expect((await definition(target))!.version).toBe(before.version + 1);
    expect((await auditActions(r.requestId)).filter((a) => a.startsWith("CHANGE_REQUEST_APPROVED"))).toHaveLength(1);
  });
});

describe("concurrency and stale proposals", () => {
  it("allows only one pending request per object, even when submitted at the same time", async () => {
    const target = col("report_generated_at");
    const a = await create(business, target, "Timestamp when the summary row was generated (UTC).");
    const b = await create(business2, target, "When the report row was produced.");
    const results = await Promise.all([
      act(business, a.requestId, "submit", { version: a.version }),
      act(business2, b.requestId, "submit", { version: b.version }),
    ]);
    expect(results.map((x) => x.status).sort()).toEqual([200, 409]);
    expect(results.find((x) => x.status === 409)!.body.error.code).toBe("ALREADY_PENDING");
  });

  it("refuses to submit a draft whose definition changed, until the draft is edited (re-based)", async () => {
    const target = col("summary_id");
    const winner = await create(business, target, "Surrogate key of the summary row.", { submit: true });
    const late = await create(business2, target, "Unique identifier of a summary row.");
    await act(governance, winner.requestId, "approve", { version: winner.version });

    const stale = await act(business2, late.requestId, "submit", { version: late.version });
    expect([stale.status, stale.body.error.code]).toEqual([409, "STALE_REQUEST"]);

    const edited = await business2.patch(`/api/change-requests/${late.requestId}`).send({ version: late.version });
    expect(edited.status).toBe(200);
    expect(edited.body.baseVersion).toBe((await definition(target))!.version);
    expect((await act(business2, late.requestId, "submit", { version: edited.body.version })).status).toBe(200);
  });

  it("refuses to approve when the definition changed after submission", async () => {
    const target = col("gross_revenue");
    const r = await create(engineer, target, "Revenue before discounts and refunds.", { submit: true });
    await owner.query("UPDATE column_definitions SET version = version + 1 WHERE full_name = $1", [target]);   // e.g. an import
    const res = await act(governance, r.requestId, "approve", { version: r.version });
    expect([res.status, res.body.error.code]).toEqual([409, "STALE_REQUEST"]);
    expect((await governance.get(`/api/change-requests/${r.requestId}`)).body.status).toBe("PENDING_APPROVAL");
  });
});

describe("rejecting and withdrawing", () => {
  it("requires a reason to reject, and a rejected request is final", async () => {
    const r = await create(business, col("net_revenue"), "TBD", { submit: true });
    expect((await act(governance, r.requestId, "reject", { version: r.version })).status).toBe(400);
    const rejected = await act(governance, r.requestId, "reject", { version: r.version, comment: "Too vague." });
    expect(rejected.body).toMatchObject({ status: "REJECTED", reviewComment: "Too vague." });
    const again = await act(business, r.requestId, "withdraw", { version: rejected.body.version });
    expect([again.status, again.body.error.code]).toEqual([409, "INVALID_STATE"]);
  });

  it("lets only the requester withdraw", async () => {
    const r = await create(business, col("total_refunds"), "Sum of refunds issued in the period.", { submit: true });
    const other = await act(business2, r.requestId, "withdraw", { version: r.version });
    expect(other.status).toBe(404);        // not theirs: they cannot even see it
    const reviewer = await act(governance, r.requestId, "withdraw", { version: r.version });
    expect([reviewer.status, reviewer.body.error.code]).toEqual([403, "NOT_REQUESTER"]);
    expect((await act(business, r.requestId, "withdraw", { version: r.version })).body.status).toBe("WITHDRAWN");
  });
});

describe("visibility", () => {
  it("shows a request only to its requester and to reviewers/auditors", async () => {
    const r = await create(business, col("total_discounts"), "Sum of discounts granted in the period.");
    expect((await business2.get(`/api/change-requests/${r.requestId}`)).status).toBe(404);
    expect((await engineer.get(`/api/change-requests/${r.requestId}`)).status).toBe(404);
    expect((await governance.get(`/api/change-requests/${r.requestId}`)).status).toBe(200);
    expect((await admin.get(`/api/change-requests/${r.requestId}`)).status).toBe(200);
  });

  it("lists my requests for everyone, the review queue only for reviewers", async () => {
    const mine = await business2.get("/api/change-requests").query({ scope: "mine" });
    expect(mine.body.items.every((i: { requester: string }) => i.requester === USERS.spare)).toBe(true);
    expect((await business.get("/api/change-requests").query({ scope: "review" })).status).toBe(403);
    const queue = await governance.get("/api/change-requests").query({ scope: "review" });
    expect(queue.status).toBe(200);
    expect(queue.body.items.length).toBeGreaterThan(0);
    expect(queue.body.items.every((i: { status: string }) => i.status === "PENDING_APPROVAL")).toBe(true);
    const submitted = queue.body.items.map((i: { submittedAt: string }) => i.submittedAt);
    expect(submitted).toEqual([...submitted].sort());       // first in, first out
  });

  it("hides a RESTRICTED definition from a Business User even in their own request", async () => {
    const target = col("gross_margin");
    const r = await create(business, target, "Net revenue minus cost of goods sold.");
    await owner.query("UPDATE change_requests SET current_values = jsonb_set(current_values, '{sensitivity}', '\"RESTRICTED\"') " +
                      "WHERE request_id = $1", [r.requestId]);     // the column was reclassified meanwhile
    const view = await business.get(`/api/change-requests/${r.requestId}`);
    expect(view.body.definitionRestricted).toBe(true);
    expect(view.body.currentValues.businessDefinition).toBeNull();
    expect((await governance.get(`/api/change-requests/${r.requestId}`)).body.definitionRestricted).toBe(false);
  });
});

describe("undocumented objects", () => {
  it("creates the first governed definition on approval", async () => {
    const target = col("gross_margin_pct");
    await owner.query("DELETE FROM column_definitions WHERE full_name = $1", [target]);    // now UNDOCUMENTED
    const res = await engineer.post("/api/change-requests").send({ objectType: "COLUMN", fullName: target, submit: true,
      proposed: { businessName: "Gross Margin %", businessDefinition: "Gross margin divided by net revenue.",
                  sensitivity: "CONFIDENTIAL" } });
    expect(res.status).toBe(201);
    expect(res.body).toMatchObject({ baseVersion: null, currentValues: null });
    const ok = await act(governance, res.body.requestId, "approve", { version: res.body.version });
    expect(ok.status).toBe(200);
    expect(await definition(target)).toMatchObject({ version: 1, source: "UI", sensitivity: "CONFIDENTIAL" });
  });
});

describe("publish queue (ADR-030)", () => {
  async function jobsFor(fullName: string) {
    const { rows } = await owner.query<{ job_id: string; status: string; change_request_id: string | null }>(
      "SELECT job_id, status, change_request_id FROM metadata_publish_jobs WHERE full_name = $1 ORDER BY job_id", [fullName]);
    return rows.map((r) => ({ ...r, job_id: Number(r.job_id), change_request_id: Number(r.change_request_id) }));
  }

  async function approved(fullName: string, text: string) {
    const r = await create(business, fullName, text, { submit: true });
    const res = await act(governance, r.requestId, "approve", { version: r.version });
    expect(res.status, JSON.stringify(res.body)).toBe(200);
    return res.body as { requestId: number; publishJob: { jobId: number } };
  }

  it("a newer approval supersedes the older pending job, so only the latest version is published", async () => {
    const target = col("cost_of_goods_sold");
    const first = await approved(target, "Purchase cost of goods sold, first wording.");
    const second = await approved(target, "Purchase cost of goods sold, second wording.");
    expect(await jobsFor(target)).toEqual([
      { job_id: first.publishJob.jobId, status: "SUPERSEDED", change_request_id: first.requestId },
      { job_id: second.publishJob.jobId, status: "PENDING", change_request_id: second.requestId },
    ]);
  });

  it("a refused (rolled-back) approval leaves no job behind", async () => {
    const target = col("operating_expenses");
    const r = await create(business, target, "Operating expenses of the business unit.", { submit: true });
    await owner.query("UPDATE column_definitions SET version = version + 1 WHERE full_name = $1", [target]);
    const res = await act(governance, r.requestId, "approve", { version: r.version });
    expect([res.status, res.body.error.code]).toEqual([409, "STALE_REQUEST"]);
    expect(await jobsFor(target)).toEqual([]);
  });

  it("lists jobs for reviewers and administrators only", async () => {
    for (const agent of [business, engineer]) expect((await agent.get("/api/publish-jobs")).status).toBe(403);
    const res = await governance.get("/api/publish-jobs").query({ status: "PENDING" });
    expect(res.status).toBe(200);
    expect(res.body.items.length).toBeGreaterThan(0);
    expect(res.body.items.every((j: { status: string }) => j.status === "PENDING")).toBe(true);
    expect(res.body.total).toBe(res.body.counts.PENDING);
    expect((await admin.get("/api/publish-jobs")).status).toBe(200);
  });

  it("lets a DGO or Administrator re-queue a FAILED job, which re-opens the request for publishing", async () => {
    const target = "ecommerce_dev.inventory.stock_movement.movement_type";
    const a = await approved(target, "Kind of stock movement, e.g. RECEIPT or SALE.");
    // What the batch job records after the last attempt fails:
    await owner.query("UPDATE metadata_publish_jobs SET status = 'FAILED', attempts = 5, last_error = 'timeout', " +
                      "finished_at = now() WHERE job_id = $1", [a.publishJob.jobId]);
    await owner.query("UPDATE change_requests SET status = 'PUBLISH_FAILED' WHERE request_id = $1", [a.requestId]);

    for (const agent of [business, engineer]) {
      expect((await agent.post(`/api/publish-jobs/${a.publishJob.jobId}/retry`).send({})).status).toBe(403);
    }
    const ok = await admin.post(`/api/publish-jobs/${a.publishJob.jobId}/retry`).send({});
    expect(ok.status, JSON.stringify(ok.body)).toBe(200);
    const again = await governance.post(`/api/publish-jobs/${a.publishJob.jobId}/retry`).send({});
    expect([again.status, again.body.error.code]).toEqual([409, "INVALID_STATE"]);
    expect((await governance.post("/api/publish-jobs/999999/retry").send({})).status).toBe(404);

    const detail = await business.get(`/api/change-requests/${a.requestId}`);
    expect(detail.body.status).toBe("APPROVED");
    expect(detail.body.publishJob).toMatchObject({ status: "PENDING", attempts: 0 });
    expect(detail.body.history.at(-1)).toMatchObject({ fromStatus: "PUBLISH_FAILED", toStatus: "APPROVED",
                                                       actor: USERS.admin });
    const { rows: [audit] } = await owner.query<{ action: string; actor_user_id: string }>(
      "SELECT action, actor_user_id FROM audit_logs WHERE entity_type = 'PUBLISH_JOB' AND entity_id = $1",
      [String(a.publishJob.jobId)]);
    expect(audit).toEqual({ action: "PUBLISH_RETRY_REQUESTED", actor_user_id: "U011" });
  });
});

describe("notifications (ADR-039)", () => {
  const IB = "ecommerce_dev.inventory.inventory_balance";
  const pending = async (agent: Agent) => {
    const res = await agent.get("/api/notifications");
    expect(res.status, JSON.stringify(res.body)).toBe(200);
    return res.body.reviewQueue as { pending: number; oldestSubmittedAt: string | null } | null;
  };

  it("tells a reviewer how many requests wait for them, and follows submit, approve and reject", async () => {
    const before = (await pending(governance))!.pending;
    const before2 = (await pending(governance2))!.pending;   // differs if earlier tests left own requests pending
    const { rows: [q] } = await owner.query<{ n: number; oldest: Date | null }>(
      `SELECT count(*)::int AS n, min(submitted_at) AS oldest FROM change_requests
        WHERE status = 'PENDING_APPROVAL' AND requester_id <> (SELECT user_id FROM users WHERE username = $1)`,
      [USERS.governance]);
    expect(before).toBe(q!.n);

    const a = await create(business, `${IB}.reorder_point`, "Stock level at which a new order is placed.", { submit: true });
    const b = await create(business, `${IB}.safety_stock_quantity`, "Buffer stock kept against demand spikes.", { submit: true });
    expect((await pending(governance))!.pending).toBe(before + 2);
    expect((await pending(governance2))!.pending).toBe(before2 + 2);     // every reviewer is told about them

    expect((await act(governance, a.requestId, "approve", { version: a.version })).status).toBe(200);
    expect((await pending(governance))!.pending).toBe(before + 1);
    expect((await act(governance, b.requestId, "reject", { version: b.version, comment: "Too vague." })).status).toBe(200);
    expect((await pending(governance))!.pending).toBe(before);
  });

  it("does not count a reviewer's own requests (they may not review them), but other reviewers see them", async () => {
    const before = (await pending(governance))!.pending;
    const before2 = (await pending(governance2))!.pending;
    const own = await create(governance, `${IB}.in_transit_quantity`, "Units shipped but not yet received.", { submit: true });
    expect(own.status).toBe("PENDING_APPROVAL");
    expect((await pending(governance))!.pending).toBe(before);
    expect((await pending(governance2))!.pending).toBe(before2 + 1);
  });

  it("gives other roles no review queue, takes no parameters and needs a session", async () => {
    for (const agent of [business, engineer, admin]) expect(await pending(agent)).toBeNull();
    expect((await governance.get("/api/notifications").query({ userId: "someone-else" })).status).toBe(400);
    expect((await business.get("/api/notifications").query({ role: "DATA_GOVERNANCE_OFFICER" })).status).toBe(400);
    expect((await request(app).get("/api/notifications")).status).toBe(401);
  });
});

describe("audit trail and least privilege", () => {
  it("serves the audit log to reviewers and administrators only", async () => {
    expect((await business.get("/api/audit-logs")).status).toBe(403);
    const res = await admin.get("/api/audit-logs").query({ action: "CHANGE_REQUEST_APPROVED" });
    expect(res.status).toBe(200);
    expect(res.body.items.length).toBeGreaterThan(0);
    expect(res.body.items[0]).toMatchObject({ action: "CHANGE_REQUEST_APPROVED", entityType: "CHANGE_REQUEST" });
    expect(res.body.items[0].details).toHaveProperty("before");
    expect(res.body.items[0].details).toHaveProperty("after");
  });

  it("keeps approval history immutable", async () => {
    await expect(owner.query("UPDATE approval_history SET comment = 'x'")).rejects.toThrow(/append-only/);
    await expect(owner.query("DELETE FROM approval_history")).rejects.toThrow(/append-only/);
  });

  it.each([
    "DELETE FROM metadata_publish_jobs",
    "UPDATE metadata_publish_jobs SET previous_comment = 'x'",
    "UPDATE metadata_publish_jobs SET definition_version = 1",
    "DELETE FROM change_requests",
    "UPDATE change_requests SET requester_id = 'U010'",
    "UPDATE table_definitions SET full_name = 'x'",
    "DELETE FROM column_definitions",
    "REFRESH MATERIALIZED VIEW catalog_search",
    "UPDATE users SET email = 'x'",
  ])("the API role cannot: %s", async (sql) => {
    await expect(db.query(sql)).rejects.toThrow(/permission denied|must be owner/);
  });

  it("the API role can refresh the search view only through the definer function", async () => {
    await expect(db.query("SELECT refresh_catalog_search()")).resolves.toBeDefined();
  });
});
