/** Catalog endpoints, called by signed-in synthetic users (a Business User unless stated otherwise). */
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import request from "supertest";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { createApp } from "../src/app.js";
import { DEFAULT_AUTH } from "../src/config.js";
import type { Database } from "../src/db.js";
import { escapeLike, type SearchItem } from "../src/queries/catalog.js";
import { N_COLUMNS, N_TABLES, signedIn, testDb, USERS } from "./helpers.js";

type Agent = Awaited<ReturnType<typeof signedIn>>;
let pool: Database;
let app: ReturnType<typeof createApp>;
let business: Agent;
let engineer: Agent;
const quiet = () => {};

beforeAll(async () => {
  pool = testDb();
  app = createApp({ db: pool, log: quiet });
  business = await signedIn(app, USERS.business);
  engineer = await signedIn(app, USERS.engineer);
});
afterAll(async () => {
  await pool.end();
});

const search = async (query: Record<string, string | number>) => {
  const res = await business.get("/api/search").query(query);
  expect(res.status).toBe(200);
  return res.body as { items: SearchItem[]; total: number; totalCapped: boolean; page: number; pageSize: number };
};

describe("health and overview", () => {
  it("reports a healthy database", async () => {
    const res = await business.get("/api/health");
    expect(res.status).toBe(200);
    expect(res.body).toEqual({ status: "ok", database: "ok" });
  });

  it("returns status counts, facets and the last sync", async () => {
    const res = await business.get("/api/catalog/overview");
    expect(res.status).toBe(200);
    const { counts, facets, lastSync, lastSuccessfulSync } = res.body;
    const sum = (o: Record<string, number>) => Object.values(o).reduce((a, b) => a + b, 0);
    expect(sum(counts.TABLE)).toBe(N_TABLES);
    expect(sum(counts.COLUMN)).toBe(N_COLUMNS);
    expect(counts.TABLE.DRIFTED).toBe(1);         // 1 table + 3 columns re-defined but not published
    expect(counts.COLUMN.DRIFTED).toBe(3);
    expect(facets.domains).toEqual(["Customer", "Finance", "Inventory", "Logistics", "Product", "Sales"]);
    expect(facets.schemas).toHaveLength(6);
    expect(lastSync.status).toBe("SUCCEEDED");
    expect(lastSuccessfulSync.runId).toBe(lastSync.runId);
  });
});

describe("search", () => {
  it("lists everything, tables first, with pagination metadata", async () => {
    const body = await search({});
    expect(body.total).toBe(N_TABLES + N_COLUMNS);
    expect(body.pageSize).toBe(20);
    expect(body.items).toHaveLength(20);
    expect(body.items.slice(0, N_TABLES).every((i) => i.objectType === "TABLE")).toBe(true);
  });

  it("ranks an exact name first", async () => {
    const body = await search({ q: "customer_info" });
    expect(body.items[0]?.fullName).toBe("ecommerce_dev.customer.customer_info");
  });

  it("matches identifier fragments and ranks name prefixes before other matches", async () => {
    const body = await search({ q: "cust", pageSize: 100 });
    expect(body.total).toBeGreaterThan(3);
    const names = body.items.map((i) => (i.columnName ?? i.tableName));
    const firstNonPrefix = names.findIndex((n) => !n.startsWith("cust"));
    expect(firstNonPrefix).toBeGreaterThan(0);
    expect(names.slice(firstNonPrefix).some((n) => n.startsWith("cust"))).toBe(false);
  });

  it("searches business definitions too", async () => {
    const table = (await business.get("/api/tables/ecommerce_dev.sales.customer_order")).body.table;
    const phrase = (table.businessDefinition as string).split(" ").slice(1, 4).join(" ");
    const body = await search({ q: phrase, type: "TABLE" });
    expect(body.items.map((i) => i.fullName)).toContain("ecommerce_dev.sales.customer_order");
  });

  it("treats LIKE wildcards literally", async () => {
    expect(escapeLike("a_b%c\\d")).toBe("a\\_b\\%c\\\\d");
    expect((await search({ q: "x%y" })).total).toBe(0);
    expect((await search({ q: "_" })).total).toBeGreaterThan(0);   // a literal underscore is common in names
  });

  it("combines filters", async () => {
    const body = await search({ type: "COLUMN", domain: "Finance", sensitivity: "INTERNAL", pageSize: 100 });
    expect(body.total).toBeGreaterThan(0);
    for (const i of body.items) {
      expect([i.objectType, i.dataDomain, i.sensitivity]).toEqual(["COLUMN", "Finance", "INTERNAL"]);
    }
  });

  it("filters by reconciliation status", async () => {
    const body = await search({ status: "DRIFTED" });
    expect(body.total).toBe(4);
    expect(body.items.every((i) => i.fullName.startsWith("ecommerce_dev.sales.customer_order"))).toBe(true);
  });

  it("paginates and reports the total past the last page", async () => {
    const last = await search({ page: 5, pageSize: 50 });
    expect(last.items).toHaveLength(N_TABLES + N_COLUMNS - 200);
    expect(last.totalCapped).toBe(false);
    const beyond = await search({ page: 6, pageSize: 50 });
    expect(beyond.items).toHaveLength(0);
    expect(beyond.total).toBe(N_TABLES + N_COLUMNS);
  });

  it("pages are stable and do not overlap", async () => {
    const a = await search({ page: 1, pageSize: 30 });
    const b = await search({ page: 2, pageSize: 30 });
    const names = [...a.items, ...b.items].map((i) => i.fullName);
    expect(new Set(names).size).toBe(60);
  });

  it("refuses to page beyond the result window", async () => {
    const res = await business.get("/api/search").query({ page: 101, pageSize: 100 });
    expect(res.status).toBe(400);
    expect(res.body.error.details[0].message).toMatch(/first 10000 results/);
  });

  it("matches business names and is case-insensitive", async () => {
    const lower = await search({ q: "customer order", type: "TABLE" });
    const upper = await search({ q: "CUSTOMER ORDER", type: "TABLE" });
    expect(upper.items.map((i) => i.fullName)).toEqual(lower.items.map((i) => i.fullName));
    expect(lower.total).toBeGreaterThan(0);
  });

  it.each([
    [{ pageSize: 1000 }, "pageSize"],
    [{ page: 0 }, "page"],
    [{ type: "VIEW" }, "type"],
    [{ status: "BOGUS" }, "status"],
    [{ schema: "Bad-Name" }, "schema"],
    [{ q: "x".repeat(101) }, "q"],
    [{ unknown: "1" }, null],
  ])("rejects invalid parameters %j", async (query, field) => {
    const res = await business.get("/api/search").query(query);
    expect(res.status).toBe(400);
    expect(res.body.error.code).toBe("INVALID_REQUEST");
    if (field) expect(res.body.error.details.map((d: { field: string }) => d.field)).toContain(field);
  });
});

describe("restricted metadata (ADR-009, viewer from the session)", () => {
  it("hides RESTRICTED column definitions from a business user", async () => {
    const body = await search({ type: "COLUMN", sensitivity: "RESTRICTED", pageSize: 100 });
    expect(body.total).toBeGreaterThan(0);
    for (const i of body.items) {
      expect(i.definitionRestricted).toBe(true);
      expect(i.businessDefinition).toBeNull();
    }
  });

  it("does not let a business user find a RESTRICTED column by its definition text", async () => {
    const res = await engineer.get("/api/search")
      .query({ type: "COLUMN", sensitivity: "RESTRICTED", pageSize: 100 });
    const restricted = (res.body.items as SearchItem[]).find((i) => i.businessDefinition);
    expect(restricted).toBeDefined();
    const text = restricted!.businessDefinition!;

    const asEngineer = await engineer.get("/api/search").query({ q: text });
    expect((asEngineer.body.items as SearchItem[]).map((i) => i.fullName)).toContain(restricted!.fullName);
    const asBusiness = await search({ q: text });
    expect(asBusiness.items.map((i) => i.fullName)).not.toContain(restricted!.fullName);
  });

  it("masks definitions and UC comments in table detail", async () => {
    const res = await business.get("/api/tables/ecommerce_dev.customer.customer_info");
    expect(res.status).toBe(200);
    const hidden = (res.body.columns as Array<SearchItem & { ucComment: string | null }>)
      .filter((c) => c.sensitivity === "RESTRICTED");
    expect(hidden.length).toBeGreaterThan(0);
    for (const c of hidden) expect([c.businessDefinition, c.ucComment, c.definitionRestricted]).toEqual([null, null, true]);

    const asEngineer = await engineer.get("/api/tables/ecommerce_dev.customer.customer_info");
    const visible = (asEngineer.body.columns as SearchItem[]).filter((c) => c.sensitivity === "RESTRICTED");
    expect(visible.every((c) => c.businessDefinition && !c.definitionRestricted)).toBe(true);
  });

  it("ignores any client attempt to claim a role", async () => {
    const res = await business.get("/api/search").set("X-Role", "ADMINISTRATOR")
      .query({ type: "COLUMN", sensitivity: "RESTRICTED" });
    expect((res.body.items as SearchItem[]).every((i) => i.businessDefinition === null)).toBe(true);
  });
});

describe("table detail", () => {
  it("returns the table and its columns in ordinal order", async () => {
    const res = await business.get("/api/tables/ecommerce_dev.sales.customer_order");
    expect(res.status).toBe(200);
    const { table, columns } = res.body;
    expect(table).toMatchObject({ objectType: "TABLE", dataDomain: "Sales", syncStatus: "DRIFTED", definitionVersion: 2 });
    expect(table.ucComment).not.toBe(table.businessDefinition);      // UC still has the old comment
    const positions = columns.map((c: { ordinalPosition: number }) => c.ordinalPosition);
    expect(positions).toEqual([...positions].sort((a, b) => a - b));
    expect(columns.every((c: SearchItem) => c.dataDomain === "Sales")).toBe(true);   // inherited from the table
  });

  it("returns 404 for an unknown table and 400 for a malformed name", async () => {
    expect((await business.get("/api/tables/ecommerce_dev.sales.nope")).status).toBe(404);
    for (const bad of ["DROP%20TABLE%20x", "a.b", "a.b.c.d", "ecommerce_dev.sales.Customer"]) {
      const res = await business.get(`/api/tables/${bad}`);
      expect(res.status).toBe(400);
    }
  });
});

describe("sync runs and errors", () => {
  it("lists recent sync runs and validates the limit", async () => {
    const res = await business.get("/api/sync-runs").query({ limit: 5 });
    expect(res.status).toBe(200);
    expect(res.body.items[0]).toMatchObject({ mode: "FULL", status: "SUCCEEDED" });
    expect((await business.get("/api/sync-runs").query({ limit: 0 })).status).toBe(400);
  });

  it("returns JSON 404 for unknown endpoints", async () => {
    const res = await business.get("/api/nope");
    expect(res.status).toBe(404);
    expect(res.body.error.code).toBe("NOT_FOUND");
  });

  it("hides internal error details", async () => {
    const fail = async (): Promise<never> => { throw new Error('relation "secret_table" does not exist'); };
    const failing: Database = { query: fail, transaction: fail, end: async () => {} };
    const logged: unknown[] = [];
    // A well-formed session cookie makes the session lookup reach the (failing) database.
    const res = await request(createApp({ db: failing, log: (_m, e) => logged.push(e) })).get("/api/search")
      .set("Cookie", `datahub_session=${"a".repeat(43)}`);
    expect(res.status).toBe(500);
    expect(res.body).toEqual({ error: { code: "INTERNAL_ERROR", message: "internal server error" } });
    expect(JSON.stringify(res.body)).not.toContain("secret_table");
    expect(logged.some(Boolean)).toBe(true);
  });

  it("sends security headers", async () => {
    const res = await business.get("/api/health");
    expect(res.headers["x-content-type-options"]).toBe("nosniff");
    expect(res.headers["x-powered-by"]).toBeUndefined();
  });
});

describe("least privilege (the API role reads serving views; writes only sessions, audit and lockout)", () => {
  it.each([
    "DELETE FROM metadata_sync_runs",
    "UPDATE catalog_search SET business_name = 'x'",
    "SELECT * FROM uc_tables",
    "CREATE TABLE hack (id int)",
    "REFRESH MATERIALIZED VIEW catalog_search",
    "SELECT email FROM users",
    "UPDATE users SET role = 'ADMINISTRATOR'",
    "UPDATE users SET password_hash = 'x'",
    "INSERT INTO users (user_id, username, department, role, email) VALUES ('X1', 'xx.x', 'd', 'ADMINISTRATOR', 'e')",
    "DELETE FROM user_sessions",
    "UPDATE user_sessions SET expires_at = now() + interval '1 year'",
    "UPDATE audit_logs SET action = 'X'",
    "DELETE FROM audit_logs",
  ])("rejects: %s", async (sql) => {
    await expect(pool.query(sql)).rejects.toThrow(/permission denied|must be owner/);
  });
});

describe("serving the built UI on the same origin (Phase 9a)", () => {
  let dir: string;
  let web: ReturnType<typeof createApp>;
  beforeAll(() => {
    dir = mkdtempSync(join(tmpdir(), "datahub-web-"));
    mkdirSync(join(dir, "assets"));
    writeFileSync(join(dir, "index.html"), "<!doctype html><title>DataHub AI</title>");
    writeFileSync(join(dir, "assets", "index-abc123.js"), "console.log(1)");
    web = createApp({ db: pool, log: quiet, webDistDir: dir });
  });
  afterAll(() => rmSync(dir, { recursive: true, force: true }));

  it("serves index.html for the root and for client-side routes, never cached", async () => {
    for (const path of ["/", "/tables/ecommerce_dev.sales.customer_order", "/assistant"]) {
      const res = await request(web).get(path);
      expect(res.status).toBe(200);
      expect(res.headers["content-type"]).toMatch(/text\/html/);
      expect(res.headers["cache-control"]).toBe("no-cache");
      expect(res.text).toContain("DataHub AI");
    }
  });

  it("serves hashed assets with a long cache and 404s a missing asset", async () => {
    const res = await request(web).get("/assets/index-abc123.js");
    expect(res.status).toBe(200);
    expect(res.headers["cache-control"]).toContain("immutable");
    expect((await request(web).get("/assets/missing.js")).status).toBe(404);
  });

  it("keeps /api JSON: an unknown endpoint is a JSON 404 and the API still needs a session", async () => {
    const unknown = await request(web).get("/api/does-not-exist");
    expect(unknown.status).toBe(401);           // authentication runs before routing, as without the UI
    expect(unknown.headers["content-type"]).toMatch(/json/);
    const health = await request(web).get("/api/health");
    expect(health.status).toBe(200);
    expect(health.headers["content-type"]).toMatch(/json/);
  });

  it("sends the security headers (CSP) with the page", async () => {
    const res = await request(web).get("/");
    expect(res.headers["content-security-policy"]).toContain("default-src 'self'");
    expect(res.headers["x-content-type-options"]).toBe("nosniff");
    expect(res.headers["content-security-policy"]).not.toContain("upgrade-insecure-requests");   // plain HTTP
    const https = createApp({ db: pool, log: quiet, webDistDir: dir, auth: { ...DEFAULT_AUTH, cookieSecure: true } });
    expect((await request(https).get("/")).headers["content-security-policy"]).toContain("upgrade-insecure-requests");
  });

  it("does not serve the UI unless configured (development: Vite serves it)", async () => {
    expect((await request(app).get("/")).status).toBe(404);
  });
});
