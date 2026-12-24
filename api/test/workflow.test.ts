/**
 * Change-request workflow (Phase 5b; two stages since Phase 10a, ADR-040): permissions, separation of duties, HOD
 * routing from the HR hierarchy, state machine, optimistic concurrency,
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
/** Heads of department from sample_data/hr_employees.csv, signed in by username. */
const HOD_OF: Record<string, string> = {
  [USERS.business]: "shawn.mckay",        // Supply Chain: jill.rhodes -> head
  [USERS.spare]: "erin.herrera",          // Sales: robert.robinson -> team lead -> head
  [USERS.engineer]: "robin.ellis",        // Data & Analytics, via a team lead
  [USERS.governance]: "nancy.edwards",    // Data Governance (the head is a Data Governance Officer too)
  "janet.williams": "nancy.edwards",
};
const hods = new Map<string, Agent>();

beforeAll(async () => {
  db = testDb();
  owner = ownerDb();
  refresher = new SearchRefresher(db, () => {});
  app = createApp({ db, log: () => {}, refresher });
  [business, business2, engineer, governance, governance2, admin] = await Promise.all([
    signedIn(app, USERS.business), signedIn(app, USERS.spare), signedIn(app, USERS.engineer),
    signedIn(app, USERS.governance), signedIn(app, "janet.williams"), signedIn(app, USERS.admin),
  ]);
  for (const username of new Set(Object.values(HOD_OF))) hods.set(username, await signedIn(app, username));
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

/** The first stage: the request's head of department approves it, so it reaches Data Governance. */
async function hodApproves(r: { requestId: number; version: number; hod: { username: string | null } }) {
  const res = await act(hods.get(r.hod.username!)!, r.requestId, "approve", { version: r.version });
  expect(res.status, JSON.stringify(res.body)).toBe(200);
  expect(res.body.status).toBe("PENDING_APPROVAL");
  return res.body as { requestId: number; version: number; status: string };
}

/** Submit as `agent` and pass the HOD stage: a request waiting for the governance decision. */
async function toGovernance(agent: Agent, fullName: string, text: string) {
  const r = await create(agent, fullName, text, { submit: true });
  expect(r.status).toBe("PENDING_HOD_APPROVAL");
  return hodApproves(r as never);
}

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
    const submitted = await create(business, target, "ISO 4217 code of the reporting currency, e.g. EUR.", { submit: true });
    expect(submitted).toMatchObject({ status: "PENDING_HOD_APPROVAL", version: 2,
                                      hod: { username: "shawn.mckay", routing: "DEPARTMENT_HEAD", approvedAt: null } });
    const early = await act(governance, submitted.requestId, "approve", { version: submitted.version });
    expect([early.status, early.body.error.code]).toEqual([403, "NOT_HOD"]);       // the HOD decides first
    const r = await hodApproves(submitted as never);
    expect(r.version).toBe(3);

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
    expect(ok.body.history.map((h: { toStatus: string }) => h.toStatus))
      .toEqual(["DRAFT", "PENDING_HOD_APPROVAL", "PENDING_APPROVAL", "APPROVED"]);

    const after = (await definition(target))!;
    expect(after).toMatchObject({ business_definition: "ISO 4217 code of the reporting currency, e.g. EUR.",
                                  version: before.version + 1, source: "UI",
                                  last_change_request_id: String(r.requestId) });
    expect(await auditActions(r.requestId)).toEqual([
      "CHANGE_REQUEST_CREATED:U003", "CHANGE_REQUEST_SUBMITTED:U003", "CHANGE_REQUEST_HOD_APPROVED:U049",
      "CHANGE_REQUEST_APPROVED:U010"]);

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
    const r = await toGovernance(governance, col("sales_channel"), "Channel of the sale: WEB, APP or STORE.");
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
    const r = await toGovernance(business, target, "Business unit that owns the revenue line.");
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
    const winner = await toGovernance(business, target, "Surrogate key of the summary row.");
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
    const r = await toGovernance(engineer, target, "Revenue before discounts and refunds.");
    await owner.query("UPDATE column_definitions SET version = version + 1 WHERE full_name = $1", [target]);   // e.g. an import
    const res = await act(governance, r.requestId, "approve", { version: r.version });
    expect([res.status, res.body.error.code]).toEqual([409, "STALE_REQUEST"]);
    expect((await governance.get(`/api/change-requests/${r.requestId}`)).body.status).toBe("PENDING_APPROVAL");
  });
});

describe("rejecting and withdrawing", () => {
  it("requires a reason to reject, and a rejected request is final", async () => {
    const r = await toGovernance(business, col("net_revenue"), "TBD");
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
    const atGovernance = await hodApproves(res.body);       // a registration goes through both stages too
    const ok = await act(governance, res.body.requestId, "approve", { version: atGovernance.version });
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
    const r = await toGovernance(business, fullName, text);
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
    const r = await toGovernance(business, target, "Operating expenses of the business unit.");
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

describe("head-of-department stage (ADR-040)", () => {
  const INV = "ecommerce_dev.finance.invoice_details";
  const DT = "ecommerce_dev.logistics.delivery_tracking";

  it("finds the HOD through a team lead; only that HOD may see and decide it at this stage, whatever their role", async () => {
    const r = await create(business2, `${INV}.due_date`, "Last day on which payment of the invoice is due.", { submit: true });
    expect(r).toMatchObject({ status: "PENDING_HOD_APPROVAL", hod: { username: "erin.herrera", routing: "DEPARTMENT_HEAD" } });
    const erin = hods.get("erin.herrera")!;                         // a Business User: the right comes from HR
    expect((await erin.get(`/api/change-requests/${r.requestId}`)).body.allowedActions).toEqual(["approve", "reject"]);
    const queue = await erin.get("/api/change-requests").query({ scope: "hod" });
    expect(queue.body.items.map((i: { requestId: number }) => i.requestId)).toContain(r.requestId);
    expect(queue.body.items.every((i: { status: string; hod: string }) =>
      i.status === "PENDING_HOD_APPROVAL" && i.hod === "erin.herrera")).toBe(true);

    expect((await business.get(`/api/change-requests/${r.requestId}`)).status).toBe(404);          // another user
    for (const other of [governance, hods.get("shawn.mckay")!]) {
      const res = await act(other, r.requestId, "approve", { version: r.version });
      expect([res.status, res.body.error.code]).toEqual(other === governance ? [403, "NOT_HOD"] : [404, "NOT_FOUND"]);
    }

    const ok = await act(erin, r.requestId, "approve", { version: r.version, comment: "Fine for Sales." });
    expect(ok.body).toMatchObject({ status: "PENDING_APPROVAL", hod: { username: "erin.herrera", comment: "Fine for Sales." } });
    expect(ok.body.hod.approvedAt).not.toBeNull();
    const final = await act(erin, r.requestId, "approve", { version: ok.body.version });
    expect([final.status, final.body.error.code]).toEqual([409, "INVALID_STATE"]);   // the final decision is governance's
  });

  it("decides once when the HOD clicks twice at the same time", async () => {
    const r = await create(business, `${INV}.invoice_status`, "Lifecycle status of the invoice.", { submit: true });
    const shawn = hods.get("shawn.mckay")!;
    const results = await Promise.all([act(shawn, r.requestId, "approve", { version: r.version }),
                                       act(shawn, r.requestId, "approve", { version: r.version })]);
    expect(results.map((x) => x.status).sort()).toEqual([200, 409]);
    expect((await auditActions(r.requestId)).filter((a) => a.startsWith("CHANGE_REQUEST_HOD_APPROVED"))).toHaveLength(1);
  });

  it("lets the HOD reject with a reason, which ends the request", async () => {
    const r = await create(business, `${INV}.paid_date`, "Paid.", { submit: true });
    const shawn = hods.get("shawn.mckay")!;
    expect((await act(shawn, r.requestId, "reject", { version: r.version })).status).toBe(400);
    const res = await act(shawn, r.requestId, "reject", { version: r.version, comment: "Too short." });
    expect(res.body).toMatchObject({ status: "REJECTED", reviewer: "shawn.mckay", reviewComment: "Too short.",
                                     hod: { approvedAt: null } });
    const { rows: [a] } = await owner.query<{ details: { stage: string } }>(
      "SELECT details FROM audit_logs WHERE action = 'CHANGE_REQUEST_REJECTED' AND entity_id = $1", [String(r.requestId)]);
    expect(a!.details.stage).toBe("HOD");
  });

  it("needs two different people: the HOD who approved cannot give the final approval (API and database)", async () => {
    const r = await toGovernance(governance2, `${INV}.invoice_number`, "Human-readable invoice number, e.g. INV-2026-0001.");
    const nancy = hods.get("nancy.edwards")!;                        // head of Data Governance, also an officer
    const same = await act(nancy, r.requestId, "approve", { version: r.version });
    expect([same.status, same.body.error.code]).toEqual([403, "SAME_APPROVER"]);
    await expect(owner.query(
      "UPDATE change_requests SET status = 'APPROVED', reviewer_id = hod_user_id, reviewed_at = now() WHERE request_id = $1",
      [r.requestId])).rejects.toThrow(/change_requests_two_approvers/);
    expect((await act(governance, r.requestId, "approve", { version: r.version })).status).toBe(200);
  });

  it("sends a HOD's own request to the next head up, and a top-level head's straight to governance", async () => {
    const tasha = await signedIn(app, "tasha.valencia");             // Head of Logistics, under Supply Chain
    const up = await create(tasha, `${DT}.event_code`, "Code of the tracking event, e.g. DELIVERED.", { submit: true });
    expect(up).toMatchObject({ status: "PENDING_HOD_APPROVAL", hod: { username: "shawn.mckay", routing: "NEXT_HEAD_UP" } });

    const erin = hods.get("erin.herrera")!;                          // Head of Sales, reports to the CEO (no account)
    const top = await create(erin, `${DT}.event_city`, "City where the tracking event happened.", { submit: true });
    expect(top).toMatchObject({ status: "PENDING_APPROVAL", hod: { username: null, routing: "TOP_OF_ORGANISATION" } });
  });

  it("refuses to submit when HR has no record of the requester or their head cannot sign in (fail closed)", async () => {
    await owner.query("DELETE FROM hr_employees WHERE user_id = 'U042'");      // courtney.conner, a leaf
    const courtney = await signedIn(app, "courtney.conner");
    const draft = await create(courtney, `${DT}.courier_id`, "Courier company that carried the parcel.");
    const noRecord = await act(courtney, draft.requestId, "submit", { version: draft.version });
    expect([noRecord.status, noRecord.body.error.code]).toEqual([409, "NO_HR_RECORD"]);

    const jesse = await signedIn(app, "jesse.garcia");               // Customer Service -> daniel.graham
    await owner.query("UPDATE users SET is_active = false WHERE username = 'daniel.graham'");
    try {
      const res = await jesse.post("/api/change-requests").send({ objectType: "COLUMN", fullName: `${DT}.shipment_id`,
        submit: true, proposed: await proposal(`${DT}.shipment_id`, "Shipment the tracking event belongs to.") });
      expect([res.status, res.body.error.code]).toEqual([409, "HOD_UNAVAILABLE"]);
    } finally {
      await owner.query("UPDATE users SET is_active = true WHERE username = 'daniel.graham'");
    }
    expect((await owner.query("SELECT 1 FROM change_requests WHERE full_name = $1", [`${DT}.shipment_id`])).rowCount).toBe(0);
  });

  it("keeps the HOD chosen at submission when HR changes later (a snapshot)", async () => {
    const r = await create(business, `${DT}.tracking_number`, "Courier tracking number of the parcel.", { submit: true });
    await owner.query("UPDATE hr_employees SET is_department_head = false WHERE user_id = 'U049'");
    try {
      const view = await hods.get("shawn.mckay")!.get(`/api/change-requests/${r.requestId}`);
      expect(view.body).toMatchObject({ hod: { username: "shawn.mckay" }, allowedActions: ["approve", "reject"] });
    } finally {
      await owner.query("UPDATE hr_employees SET is_department_head = true WHERE user_id = 'U049'");
    }
  });
});

describe("e-mail to the head of department (ADR-041)", () => {
  const DT = "ecommerce_dev.logistics.delivery_tracking";
  async function emailsFor(requestId: number) {
    const { rows } = await owner.query<{ kind: string; recipient_user_id: string; status: string }>(
      "SELECT kind, recipient_user_id, status FROM email_outbox WHERE change_request_id = $1", [requestId]);
    return rows;
  }

  it("queues one e-mail for the HOD in the submit transaction, storing ids only", async () => {
    const draft = await create(business, `${DT}.event_description`, "Free-text description of the tracking event.");
    expect(await emailsFor(draft.requestId)).toEqual([]);                    // a draft notifies nobody
    const sub = await act(business, draft.requestId, "submit", { version: draft.version });
    expect(sub.status).toBe(200);
    expect(await emailsFor(draft.requestId)).toEqual(
      [{ kind: "HOD_APPROVAL_REQUESTED", recipient_user_id: "U049", status: "PENDING" }]);
    const { rows: [cols] } = await owner.query<{ names: string[] }>(
      "SELECT array_agg(column_name::text) AS names FROM information_schema.columns WHERE table_name = 'email_outbox'");
    expect(cols!.names.some((n) => /address|email$|body|subject/.test(n))).toBe(false);

    const view = await hods.get("shawn.mckay")!.get(`/api/change-requests/${draft.requestId}`);
    expect(view.body.hod.email).toEqual({ status: "PENDING", sentAt: null });
    expect(JSON.stringify(view.body)).not.toMatch(/@/);                       // never an address in the API
  });

  it("queues nothing when the request skips the HOD stage at the top of the organisation", async () => {
    const top = await create(hods.get("erin.herrera")!, `${DT}.event_country_code`, "Country of the tracking event.",
                             { submit: true });
    expect(top).toMatchObject({ status: "PENDING_APPROVAL", hod: { routing: "TOP_OF_ORGANISATION", email: null } });
    expect(await emailsFor(top.requestId)).toEqual([]);
  });
});

describe("notifications (ADR-039, ADR-040)", () => {
  const IB = "ecommerce_dev.inventory.inventory_balance";
  type Queue = { pending: number; oldestSubmittedAt: string | null };
  const queues = async (agent: Agent) => {
    const res = await agent.get("/api/notifications");
    expect(res.status, JSON.stringify(res.body)).toBe(200);
    return res.body as { reviewQueue: Queue | null; hodQueue: Queue };
  };
  const review = async (agent: Agent) => (await queues(agent)).reviewQueue!.pending;
  const hodCount = async (agent: Agent) => (await queues(agent)).hodQueue.pending;

  it("counts a request for its HOD first, then for the reviewers, and follows approve and reject", async () => {
    const shawn = hods.get("shawn.mckay")!;
    const [before, before2, hodBefore] = [await review(governance), await review(governance2), await hodCount(shawn)];
    const { rows: [q] } = await owner.query<{ n: number }>(
      `SELECT count(*)::int AS n FROM change_requests WHERE status = 'PENDING_APPROVAL'
          AND requester_id <> 'U010' AND hod_user_id IS DISTINCT FROM 'U010'`);
    expect(before).toBe(q!.n);

    const a = await create(business, `${IB}.reorder_point`, "Stock level at which a new order is placed.", { submit: true });
    const b = await create(business, `${IB}.safety_stock_quantity`, "Buffer stock kept against demand spikes.", { submit: true });
    expect(await hodCount(shawn)).toBe(hodBefore + 2);
    expect(await review(governance)).toBe(before);                   // not yet: the HOD decides first

    const a2 = await hodApproves(a as never);
    const b2 = await hodApproves(b as never);
    expect(await hodCount(shawn)).toBe(hodBefore);
    expect(await review(governance)).toBe(before + 2);
    expect(await review(governance2)).toBe(before2 + 2);             // every reviewer is told about them

    expect((await act(governance, a2.requestId, "approve", { version: a2.version })).status).toBe(200);
    expect(await review(governance)).toBe(before + 1);
    expect((await act(governance, b2.requestId, "reject", { version: b2.version, comment: "Too vague." })).status).toBe(200);
    expect(await review(governance)).toBe(before);
  });

  it("does not count requests a reviewer may not decide: their own, or ones they approved as HOD", async () => {
    const nancy = hods.get("nancy.edwards")!;
    const [mine, other, asHod] = [await review(governance), await review(governance2), await review(nancy)];
    await toGovernance(governance, `${IB}.in_transit_quantity`, "Units shipped but not yet received.");
    expect(await review(governance)).toBe(mine);                     // linda's own request
    expect(await review(nancy)).toBe(asHod);                         // nancy approved it as HOD
    expect(await review(governance2)).toBe(other + 1);               // janet may decide it
  });

  it("gives other roles no review queue but a HOD count, takes no parameters and needs a session", async () => {
    for (const agent of [business, engineer, admin]) {
      expect(await queues(agent)).toMatchObject({ reviewQueue: null, hodQueue: { pending: 0, oldestSubmittedAt: null } });
    }
    expect((await governance.get("/api/notifications").query({ userId: "someone-else" })).status).toBe(400);
    expect((await business.get("/api/notifications").query({ role: "DATA_GOVERNANCE_OFFICER" })).status).toBe(400);
    expect((await request(app).get("/api/notifications")).status).toBe(401);
  });
});

describe("decision notifications for the requester (ADR-042)", () => {
  const IB = "ecommerce_dev.inventory.inventory_balance";
  type Item = { requestId: number; objectType: string; fullName: string; outcome: string; stage: string; decidedAt: string };
  type Decisions = { unseen: number; latestDecidedAt: string | null; items: Item[] };
  const decisions = async (agent: Agent) => {
    const res = await agent.get("/api/notifications");
    expect(res.status, JSON.stringify(res.body)).toBe(200);
    return res.body.decisions as Decisions;
  };
  const seen = (agent: Agent, body: Record<string, unknown>) => agent.post("/api/notifications/decisions/seen").send(body);
  const dismissAll = async (agent: Agent) => {
    const d = await decisions(agent);
    if (d.latestDecidedAt) expect((await seen(agent, { upTo: d.latestDecidedAt })).status).toBe(200);
    expect((await decisions(agent)).unseen).toBe(0);
  };

  it("tells the requester about approvals and rejections at both stages until they dismiss them", async () => {
    await dismissAll(business);
    const shawn = hods.get("shawn.mckay")!;

    const a = await toGovernance(business, `${IB}.on_hand_quantity`, "Units physically in the warehouse.");
    expect((await decisions(business)).unseen).toBe(0);              // HOD approval alone is not a decision
    expect((await act(governance, a.requestId, "approve", { version: a.version })).status).toBe(200);
    const b = await create(business, `${IB}.reserved_quantity`, "Units held for open orders.", { submit: true });
    expect((await act(shawn, b.requestId, "reject", { version: b.version, comment: "Say which orders." })).status).toBe(200);

    const d = await decisions(business);
    expect(d.unseen).toBe(2);
    expect(d.items.map((i) => [i.requestId, i.outcome, i.stage])).toEqual([
      [b.requestId, "REJECTED", "HOD"], [a.requestId, "APPROVED", "GOVERNANCE"]]);   // newest first
    expect(d.items[0]).toMatchObject({ objectType: "COLUMN", fullName: `${IB}.reserved_quantity` });
    expect(Object.keys(d.items[0]!).sort()).toEqual(["decidedAt", "fullName", "objectType", "outcome", "requestId", "stage"]);
    expect(JSON.stringify(d)).not.toContain("Say which orders.");    // no comment, no definition text
    expect(d.latestDecidedAt).toBe(d.items[0]!.decidedAt);
    expect(d.latestDecidedAt).toMatch(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$/);   // microseconds survive the round trip

    for (const other of [business2, governance, shawn]) {            // nobody else is told about them
      expect((await decisions(other)).items.map((i) => i.requestId)).not.toContain(a.requestId);
    }

    const res = await seen(business, { upTo: d.latestDecidedAt });
    expect(res.status).toBe(200);
    expect(res.body).toEqual({ unseen: 0, latestDecidedAt: null, items: [] });
    expect((await decisions(business)).unseen).toBe(0);
  });

  it("moves the cursor forward only and never past now", async () => {
    await dismissAll(business);
    expect((await seen(business, { upTo: "2000-01-01T00:00:00Z" })).status).toBe(200);   // backwards: ignored
    expect((await decisions(business)).unseen).toBe(0);
    expect((await seen(business, { upTo: "2999-01-01T00:00:00Z" })).status).toBe(200);   // future: capped at now
    const r = await create(business, `${IB}.available_quantity`, "On hand minus reserved units.", { submit: true });
    const shawn = hods.get("shawn.mckay")!;
    expect((await act(shawn, r.requestId, "reject", { version: r.version, comment: "Duplicate." })).status).toBe(200);
    expect((await decisions(business)).items.map((i) => i.requestId)).toEqual([r.requestId]);
    await dismissAll(business);
  });

  it("keeps a decision that arrives after the one displayed", async () => {
    await dismissAll(business);
    const shawn = hods.get("shawn.mckay")!;
    const first = await create(business, `${IB}.last_stock_count_date`, "Date of the last physical count.", { submit: true });
    expect((await act(shawn, first.requestId, "reject", { version: first.version, comment: "Which count?" })).status).toBe(200);
    const shown = await decisions(business);                         // the user sees one decision ...
    const late = await create(business, `${IB}.inventory_value`, "Value of the stock at cost.", { submit: true });
    expect((await act(shawn, late.requestId, "reject", { version: late.version, comment: "Which cost?" })).status).toBe(200);
    const after = await seen(business, { upTo: shown.latestDecidedAt });   // ... and dismisses what was shown
    expect(after.body.items.map((i: Item) => i.requestId)).toEqual([late.requestId]);
    await dismissAll(business);
  });

  it("takes only the displayed timestamp from the client and needs a session", async () => {
    const upTo = new Date().toISOString();
    for (const body of [{}, { upTo, userId: "U001" }, { upTo: "yesterday" }, { upTo: 1 }]) {
      expect((await seen(business, body)).status, JSON.stringify(body)).toBe(400);
    }
    expect((await request(app).post("/api/notifications/decisions/seen").send({ upTo })).status).toBe(401);
  });

  it("lets the API role change only the read cursor on users", async () => {
    await expect(db.query("UPDATE users SET decisions_seen_at = now() WHERE user_id = 'U001'")).resolves.toBeDefined();
    await expect(db.query("UPDATE users SET role = 'ADMIN'")).rejects.toThrow(/permission denied/);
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
    "UPDATE email_outbox SET status = 'SENT'",
    "DELETE FROM email_outbox",
    "UPDATE hr_employees SET email = 'x'",
  ])("the API role cannot: %s", async (sql) => {
    await expect(db.query(sql)).rejects.toThrow(/permission denied|must be owner/);
  });

  it("the API role can refresh the search view only through the definer function", async () => {
    await expect(db.query("SELECT refresh_catalog_search()")).resolves.toBeDefined();
  });
});
