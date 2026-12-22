/**
 * GET /api/recommendations (Phase 7, ADR-032): own rows only, structured reasons, catalog join, read-only access.
 * Results are arranged directly as the database owner (the Python batch job is tested in the Python suite).
 */
import request from "supertest";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { createApp } from "../src/app.js";
import type { Database } from "../src/db.js";
import { ownerDb, signedIn, testDb, USERS } from "./helpers.js";

type Agent = Awaited<ReturnType<typeof signedIn>>;
let db: Database;
let owner: Database;
let app: ReturnType<typeof createApp>;
let business: Agent, engineer: Agent;
let tables: Array<{ full_name: string; business_name: string | null }>;

beforeAll(async () => {
  db = testDb();
  owner = ownerDb();
  app = createApp({ db, log: () => {} });
  [business, engineer] = await Promise.all([signedIn(app, USERS.business), signedIn(app, USERS.engineer)]);
  tables = (await owner.query<{ full_name: string; business_name: string | null }>(
    "SELECT full_name, business_name FROM catalog_search WHERE object_type = 'TABLE' ORDER BY full_name LIMIT 3")).rows;
});
beforeEach(async () => {
  await owner.query("DELETE FROM recommendation_results");
  await owner.query("DELETE FROM recommendation_runs");
});
afterAll(async () => {
  await db.end();
  await owner.end();
});

async function arrange(rows: Array<[user: string, rank: number, table: string, code: string, reasonTable?: string,
                                    reasonDomain?: string]>) {
  const { rows: [run] } = await owner.query<{ run_id: string }>(
    "INSERT INTO recommendation_runs (kind, as_of) VALUES ('GENERATE', '2026-12-22T08:00:00Z') RETURNING run_id");
  for (const [user, rank, table, code, reasonTable, reasonDomain] of rows) {
    const [c, s, t] = table.split(".");
    await owner.query(
      `INSERT INTO recommendation_results (run_id, user_id, rank, catalog_name, schema_name, table_name, score, strategy,
                                           reason_code, reason_table, reason_domain)
       VALUES ($1, $2, $3, $4, $5, $6, 0.5, $7, $8, $9, $10)`,
      [run!.run_id, user, rank, c, s, t, code === "SIMILAR_TO_VIEWED" ? "ITEM_CF" : "RULE", code, reasonTable ?? null,
       reasonDomain ?? null]);
  }
}

describe("GET /api/recommendations", () => {
  it("requires a session", async () => {
    expect((await request(app).get("/api/recommendations")).status).toBe(401);
  });

  it("returns an empty list before the first batch run", async () => {
    const res = await business.get("/api/recommendations");
    expect(res.status).toBe(200);
    expect(res.body).toEqual({ generatedAt: null, items: [] });
  });

  it("returns only the caller's own recommendations, in rank order, with structured reasons", async () => {
    const [a, b, c] = tables as [typeof tables[0], typeof tables[0], typeof tables[0]];
    await arrange([
      ["U003", 2, b.full_name, "POPULAR_IN_DOMAIN", undefined, "Sales"],
      ["U003", 1, a.full_name, "SIMILAR_TO_VIEWED", c.full_name],
      ["U001", 1, c.full_name, "POPULAR_IN_DEPARTMENT"],
    ]);
    const res = await business.get("/api/recommendations");
    expect(res.status).toBe(200);
    expect(res.body.generatedAt).toBe("2026-12-22T08:00:00.000Z");
    expect(res.body.items.map((i: { fullName: string }) => i.fullName)).toEqual([a.full_name, b.full_name]);
    expect(res.body.items[0]).toMatchObject({
      rank: 1, strategy: "ITEM_CF",
      reason: { code: "SIMILAR_TO_VIEWED", table: c.full_name, tableBusinessName: c.business_name, domain: null },
    });
    expect(res.body.items[1].reason).toEqual({ code: "POPULAR_IN_DOMAIN", table: null, tableBusinessName: null,
                                               domain: "Sales" });
    expect(Object.keys(res.body.items[0]).sort()).toEqual(
      ["businessName", "catalogName", "dataDomain", "fullName", "rank", "reason", "schemaName", "strategy",
       "syncStatus", "tableName"]);

    const own = await engineer.get("/api/recommendations");
    expect(own.body.items.map((i: { fullName: string }) => i.fullName)).toEqual([c.full_name]);
    expect((await business.get("/api/recommendations?limit=1")).body.items).toHaveLength(1);
  });

  it("rejects attempts to choose the user, and bad limits", async () => {
    expect((await business.get("/api/recommendations?userId=U001")).status).toBe(400);
    expect((await business.get("/api/recommendations?limit=0")).status).toBe(400);
    expect((await business.get("/api/recommendations?limit=21")).status).toBe(400);
  });

  it("drops tables that are no longer in the catalog", async () => {
    await arrange([["U003", 1, "gone.gone.gone", "POPULAR_OVERALL"],
                   ["U003", 2, tables[0]!.full_name, "SIMILAR_TO_VIEWED", "gone.gone.gone"]]);
    const res = await business.get("/api/recommendations");
    expect(res.body.items).toHaveLength(1);
    expect(res.body.items[0].reason).toMatchObject({ table: "gone.gone.gone", tableBusinessName: null });
  });

  it("gives the API role read-only access to recommendations", async () => {
    await arrange([["U003", 1, tables[0]!.full_name, "POPULAR_OVERALL"]]);
    await expect(db.query("UPDATE recommendation_results SET rank = 2")).rejects.toThrow(/permission denied/);
    await expect(db.query("DELETE FROM recommendation_results")).rejects.toThrow(/permission denied/);
    await expect(db.query("INSERT INTO recommendation_runs (kind, as_of) VALUES ('GENERATE', now())"))
      .rejects.toThrow(/permission denied/);
  });
});
