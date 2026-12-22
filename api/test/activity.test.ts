/**
 * Behaviour tracking (Phase 6, ADR-031): identity from the session only, input validation, duplicate suppression,
 * the RESTRICTED-column rule, "recently viewed" (own events only) and "popular datasets" (aggregates only).
 * Every test starts from an empty user_activity table.
 */
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import request from "supertest";
import { createApp } from "../src/app.js";
import { normaliseKeyword, PopularCache } from "../src/activity/routes.js";
import type { Database, Queryable } from "../src/db.js";
import { ownerDb, signedIn, testDb, USERS } from "./helpers.js";

type Agent = Awaited<ReturnType<typeof signedIn>>;
let db: Database;
let owner: Database;
let app: ReturnType<typeof createApp>;
let business: Agent, engineer: Agent;
let tables: string[];          // three real table names
let restrictedColumn: string;
let publicColumn: string;

const ids = { business: "U003", engineer: "U001", governance: "U010", admin: "U011", spare: "U005" };

beforeAll(async () => {
  db = testDb();
  owner = ownerDb();
  app = createApp({ db, log: () => {}, popularCacheMs: 0 });
  [business, engineer] = await Promise.all([signedIn(app, USERS.business), signedIn(app, USERS.engineer)]);
  tables = (await owner.query<{ full_name: string }>(
    "SELECT full_name FROM catalog_search WHERE object_type = 'TABLE' ORDER BY full_name LIMIT 3")).rows
    .map((r) => r.full_name);
  restrictedColumn = (await owner.query<{ full_name: string }>(
    "SELECT full_name FROM catalog_search WHERE object_type = 'COLUMN' AND sensitivity = 'RESTRICTED' " +
    "ORDER BY full_name LIMIT 1")).rows[0]!.full_name;
  publicColumn = (await owner.query<{ full_name: string }>(
    "SELECT full_name FROM catalog_search WHERE object_type = 'COLUMN' AND sensitivity = 'PUBLIC' " +
    "ORDER BY full_name LIMIT 1")).rows[0]!.full_name;
});
beforeEach(async () => {
  await owner.query("DELETE FROM user_activity");
});
afterAll(async () => {
  await db.end();
  await owner.end();
});

async function rows() {
  return (await owner.query<{ user_id: string; action_type: string; catalog_name: string | null;
                              table_name: string | null; column_name: string | null; search_keyword: string | null;
                              source: string }>(
    "SELECT user_id, action_type, catalog_name, table_name, column_name, search_keyword, source " +
    "FROM user_activity ORDER BY activity_id")).rows;
}

/** Arrange an event directly (as the owner), `daysAgo` days in the past. */
async function seed(userId: string, fullName: string, daysAgo: number, action = "VIEW_TABLE") {
  const [c, s, t, col] = fullName.split(".");
  await owner.query(
    `INSERT INTO user_activity (user_id, action_type, catalog_name, schema_name, table_name, column_name, occurred_at)
     VALUES ($1, $2, $3, $4, $5, $6, now() - make_interval(days => $7))`,
    [userId, action, c, s, t, col ?? null, daysAgo]);
}

describe("POST /api/activity", () => {
  it("requires a session", async () => {
    const anon = request(app);
    expect((await anon.post("/api/activity").send({ actionType: "SEARCH", keyword: "orders" })).status).toBe(401);
    expect((await anon.get("/api/activity/recent")).status).toBe(401);
    expect((await anon.get("/api/activity/popular")).status).toBe(401);
    expect(await rows()).toEqual([]);
  });

  it("records the session user, never a user sent by the client", async () => {
    const res = await business.post("/api/activity").send({ actionType: "VIEW_TABLE", fullName: tables[0] });
    expect(res.status).toBe(204);
    const forged = await business.post("/api/activity")
      .send({ actionType: "VIEW_TABLE", fullName: tables[1], userId: ids.admin });
    expect(forged.status).toBe(400);
    expect(await rows()).toEqual([expect.objectContaining({ user_id: ids.business, action_type: "VIEW_TABLE",
                                                            table_name: tables[0]!.split(".")[2], source: "UI" })]);
  });

  it("normalises search keywords", async () => {
    expect((await engineer.post("/api/activity").send({ actionType: "SEARCH", keyword: "  Customer \t  ID " }))
      .status).toBe(204);
    expect((await rows()).map((r) => r.search_keyword)).toEqual(["customer id"]);
    expect(normaliseKeyword("x".repeat(150))).toHaveLength(100);
    expect(normaliseKeyword(`${"a".repeat(99)} b`)).toBe("a".repeat(99));
  });

  it.each([
    [{ actionType: "SEARCH", keyword: "   " }],
    [{ actionType: "SEARCH", keyword: "bad\u0000byte" }],
    [{ actionType: "SEARCH", keyword: "orders", fullName: "a.b.c" }],
    [{ actionType: "VIEW_TABLE", fullName: "only.two" }],
    [{ actionType: "VIEW_TABLE", fullName: "a.b.c'; DROP TABLE users; --" }],
    [{ actionType: "VIEW_COLUMN", fullName: "a.b.c" }],
    [{ actionType: "VIEW_TABLE", fullName: "a.b.c", keyword: "x" }],
    [{ actionType: "DOWNLOAD", fullName: "a.b.c" }],
    [{}],
  ])("rejects malformed events: %j", async (body) => {
    const res = await engineer.post("/api/activity").send(body);
    expect(res.status).toBe(400);
    expect(res.body.error.code).toBe("INVALID_REQUEST");
  });

  it("rejects unknown objects and non-JSON bodies", async () => {
    const missing = await engineer.post("/api/activity").send({ actionType: "VIEW_TABLE", fullName: "a.b.no_such" });
    expect(missing.status).toBe(404);
    const form = await engineer.post("/api/activity").type("form").send("actionType=SEARCH&keyword=orders");
    expect(form.status).toBe(415);
    expect(await rows()).toEqual([]);
  });

  it("records the same event once within the duplicate window, even when requests race", async () => {
    const body = { actionType: "VIEW_TABLE", fullName: tables[0] };
    const results = await Promise.all(Array.from({ length: 5 }, () => engineer.post("/api/activity").send(body)));
    expect(results.map((r) => r.status)).toEqual([204, 204, 204, 204, 204]);
    await engineer.post("/api/activity").send(body);
    await engineer.post("/api/activity").send({ actionType: "VIEW_TABLE", fullName: tables[1] });   // different object
    await business.post("/api/activity").send(body);                                                // different user
    expect((await rows()).map((r) => `${r.user_id}:${r.table_name}`)).toEqual([
      `${ids.engineer}:${tables[0]!.split(".")[2]}`, `${ids.engineer}:${tables[1]!.split(".")[2]}`,
      `${ids.business}:${tables[0]!.split(".")[2]}`]);
  });

  it("does not store a RESTRICTED column view by someone who may not read it (ADR-009)", async () => {
    expect((await business.post("/api/activity").send({ actionType: "VIEW_COLUMN", fullName: restrictedColumn }))
      .status).toBe(204);
    expect(await rows()).toEqual([]);
    await business.post("/api/activity").send({ actionType: "VIEW_COLUMN", fullName: publicColumn });
    await engineer.post("/api/activity").send({ actionType: "VIEW_COLUMN", fullName: restrictedColumn });
    expect((await rows()).map((r) => `${r.user_id}:${r.column_name}`)).toEqual([
      `${ids.business}:${publicColumn.split(".")[3]}`, `${ids.engineer}:${restrictedColumn.split(".")[3]}`]);
  });

  it("gives the API role no way to change or delete events", async () => {
    await engineer.post("/api/activity").send({ actionType: "SEARCH", keyword: "orders" });
    await expect(db.query("UPDATE user_activity SET user_id = 'U011'")).rejects.toThrow(/permission denied/);
    await expect(db.query("DELETE FROM user_activity")).rejects.toThrow(/permission denied/);
    await expect(db.query("TRUNCATE user_activity")).rejects.toThrow(/permission denied/);
    expect(await rows()).toHaveLength(1);
  });
});

describe("GET /api/activity/recent", () => {
  it("lists only the caller's own tables, newest first, one row per table", async () => {
    await seed(ids.business, tables[0]!, 3);
    await seed(ids.business, tables[1]!, 2);
    await seed(ids.business, `${tables[0]}.some_column`, 1, "VIEW_COLUMN");   // a column view counts for its table
    await seed(ids.engineer, tables[2]!, 0);                                  // someone else's
    const res = await business.get("/api/activity/recent");
    expect(res.status).toBe(200);
    expect(res.body.items.map((t: { fullName: string }) => t.fullName)).toEqual([tables[0], tables[1]]);
    expect(Object.keys(res.body.items[0]).sort()).toEqual(
      ["businessName", "catalogName", "dataDomain", "fullName", "lastViewedAt", "schemaName", "syncStatus",
       "tableName"]);
    expect((await engineer.get("/api/activity/recent")).body.items.map((t: { fullName: string }) => t.fullName))
      .toEqual([tables[2]]);
    expect((await business.get("/api/activity/recent?limit=1")).body.items).toHaveLength(1);
    expect((await business.get("/api/activity/recent?limit=0")).status).toBe(400);
    expect((await business.get("/api/activity/recent?userId=U001")).status).toBe(400);
  });

  it("drops tables that are no longer in the catalog", async () => {
    await owner.query("INSERT INTO user_activity (user_id, action_type, catalog_name, schema_name, table_name) " +
                      "VALUES ($1, 'VIEW_TABLE', 'gone', 'gone', 'gone')", [ids.business]);
    expect((await business.get("/api/activity/recent")).body.items).toEqual([]);
  });
});

describe("GET /api/activity/popular", () => {
  it("ranks by distinct viewers in the window and hides tables with a single viewer", async () => {
    // tables[0]: 3 viewers; tables[1]: 2 viewers but many views; tables[2]: 1 viewer (hidden).
    for (const u of [ids.business, ids.engineer, ids.governance]) await seed(u, tables[0]!, 1);
    for (let i = 0; i < 6; i++) await seed(ids.admin, tables[1]!, i + 1);
    await seed(ids.spare, tables[1]!, 2);
    for (let i = 0; i < 9; i++) await seed(ids.spare, tables[2]!, 1);
    await seed(ids.admin, tables[2]!, 40);                    // outside the 30-day window
    await seed(ids.business, tables[2]!, 2, "CLICK_RECOMMENDATION");   // not a view

    const res = await business.get("/api/activity/popular");
    expect(res.status).toBe(200);
    expect(res.body.days).toBe(30);
    expect(res.body.minViewers).toBe(2);
    expect(res.body.items.map((t: { fullName: string; viewers: number; views: number }) =>
      [t.fullName, t.viewers, t.views])).toEqual([[tables[0], 3, 3], [tables[1], 2, 7]]);
    expect(Object.keys(res.body.items[0])).not.toContain("userId");

    const wide = await business.get("/api/activity/popular?days=60");
    // tables[2] now has 2 viewers and 10 views: ties on viewers are broken by views.
    expect(wide.body.items.map((t: { fullName: string }) => t.fullName)).toEqual([tables[0], tables[2], tables[1]]);
    expect((await business.get("/api/activity/popular?days=0")).status).toBe(400);
    expect((await business.get("/api/activity/popular?days=366")).status).toBe(400);
  });
});

describe("PopularCache", () => {
  it("serves one result per (days, limit) until it expires, and shares concurrent misses", async () => {
    let clock = 0;
    let queries = 0;
    const counting: Queryable = {
      query: (text, values) => { queries++; return owner.query(text, values); },
    } as Queryable;
    const cache = new PopularCache(60_000, () => clock);
    await seed(ids.business, tables[0]!, 1);
    await seed(ids.engineer, tables[0]!, 1);
    const [a, b] = await Promise.all([cache.get(counting, 30, 8), cache.get(counting, 30, 8)]);
    expect(queries).toBe(1);
    expect(a).toBe(b);
    await seed(ids.governance, tables[0]!, 1);
    clock = 59_000;
    expect((await cache.get(counting, 30, 8))[0]!.viewers).toBe(2);     // still cached
    await cache.get(counting, 60, 8);                                     // other key: queried
    expect(queries).toBe(2);
    clock = 60_000;
    expect((await cache.get(counting, 30, 8))[0]!.viewers).toBe(3);     // expired: fresh result
    expect(queries).toBe(3);
  });
});
