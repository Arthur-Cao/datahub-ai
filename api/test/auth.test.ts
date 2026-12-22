/** Sign-in, sessions, lockout, CSRF defences, role-based visibility and the audit trail (Phase 5a). */
import request from "supertest";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { createApp } from "../src/app.js";
import { hashPassword, verifyPassword } from "../src/auth/passwords.js";
import { LOCKOUT_MINUTES, MAX_FAILED_LOGINS } from "../src/auth/service.js";
import type { Database } from "../src/db.js";
import type { SearchItem } from "../src/queries/catalog.js";
import { ownerDb, signedIn, TEST_PASSWORD, testDb, USERS } from "./helpers.js";

let db: Database;
let owner: Database;
let app: ReturnType<typeof createApp>;

beforeAll(() => {
  db = testDb();
  owner = ownerDb();
  app = createApp({ db, log: () => {} });
});
afterAll(async () => {
  await db.end();
  await owner.end();
});

const login = (username: string, password = TEST_PASSWORD) =>
  request(app).post("/api/auth/login").send({ username, password });
const sessionCookie = (res: request.Response) =>
  ([] as string[]).concat(res.headers["set-cookie"] ?? []).find((c) => c.startsWith("datahub_session="));
const auditRows = async (action: string, userId: string | null) => (await owner.query<{ details: Record<string, unknown> }>(
  "SELECT details FROM audit_logs WHERE action = $1 AND actor_user_id IS NOT DISTINCT FROM $2 ORDER BY audit_id",
  [action, userId])).rows;

describe("password hashes (shared format with the Python CLI)", () => {
  it("verifies a hash produced by datahub_ai.auth.passwords", async () => {
    const fromPython = "scrypt$1024$8$1$MDEyMzQ1Njc4OWFiY2RlZg==$xXt6EAFzAOlee5Hgl8R5+kLA6sDARjRcMGtm6fZJsa8=";
    expect(await verifyPassword("correct horse battery", fromPython)).toBe(true);
    expect(await verifyPassword("correct horse batterY", fromPython)).toBe(false);
  });

  it("never verifies a malformed or tampered hash", async () => {
    const good = await hashPassword("some-password-1", { N: 1024, r: 8, p: 1 });
    expect(await verifyPassword("some-password-1", good)).toBe(true);
    for (const bad of ["", "plain-text", good.replace("scrypt", "md5"), good.replace("$1024$", "$1000$"),
                       good.replace("$1024$", `$${2 ** 21}$`), good.slice(0, -8), `${good}$extra`]) {
      expect(await verifyPassword("some-password-1", bad)).toBe(false);
    }
  });
});

describe("login and session", () => {
  it("signs in and sets an HttpOnly, SameSite=Strict session cookie", async () => {
    const res = await login(USERS.business);
    expect(res.status).toBe(200);
    expect(res.body.user).toEqual({
      userId: "U003", username: USERS.business, department: "Supply Chain", role: "BUSINESS_USER",
      canSeeRestricted: false, permissions: ["change-request:create"],
    });
    const cookie = sessionCookie(res)!;
    expect(cookie).toMatch(/HttpOnly/);
    expect(cookie).toMatch(/SameSite=Strict/);
    expect(cookie).toMatch(/Path=\//);
    expect(cookie).toMatch(/Max-Age=28800/);          // 8 hours
    expect(cookie).not.toMatch(/Secure/);             // http://127.0.0.1 development default
  });

  it("returns the current user from the session, and 401 without one", async () => {
    const agent = await signedIn(app, USERS.governance);
    const me = await agent.get("/api/auth/me");
    expect(me.body.user).toMatchObject({ role: "DATA_GOVERNANCE_OFFICER", canSeeRestricted: true });
    expect(me.body.user.permissions).toContain("change-request:review");
    const anonymous = await request(app).get("/api/auth/me");
    expect(anonymous.status).toBe(401);
    expect(anonymous.body.error.code).toBe("UNAUTHENTICATED");
  });

  it("requires a session for every catalog endpoint except health", async () => {
    for (const path of ["/api/search", "/api/catalog/overview", "/api/tables/ecommerce_dev.sales.customer_order",
                        "/api/sync-runs"]) {
      expect((await request(app).get(path)).status).toBe(401);
    }
    expect((await request(app).get("/api/health")).status).toBe(200);
    // A forged cookie value is not a session.
    const forged = await request(app).get("/api/search").set("Cookie", `datahub_session=${"A".repeat(43)}`);
    expect(forged.status).toBe(401);
  });

  it("accepts the username case-insensitively and trimmed", async () => {
    expect((await login("  JILL.Rhodes ")).status).toBe(200);
  });

  it("gives the same answer for an unknown user and a wrong password", async () => {
    const unknown = await login("no.such.user", "whatever-password");
    const wrong = await login(USERS.engineer, "wrong-password-123");
    expect(unknown.status).toBe(401);
    expect(wrong.status).toBe(401);
    expect(unknown.body).toEqual(wrong.body);
    expect(unknown.body).toEqual({ error: { code: "INVALID_CREDENTIALS", message: "Invalid username or password" } });
    expect(sessionCookie(wrong)).toBeUndefined();
  });

  it("stores only a SHA-256 of the session token", async () => {
    const res = await login(USERS.admin);
    const token = sessionCookie(res)!.split(";")[0]!.split("=")[1]!;
    const { rows } = await owner.query<{ n: number }>(
      "SELECT count(*)::int AS n FROM user_sessions WHERE token_hash = sha256(convert_to($1, 'UTF8'))", [token]);
    expect(rows[0]!.n).toBe(1);
  });

  it("logout revokes the session on the server", async () => {
    const res = await login(USERS.engineer);
    const cookie = sessionCookie(res)!.split(";")[0]!;
    expect((await request(app).get("/api/auth/me").set("Cookie", cookie)).status).toBe(200);

    const out = await request(app).post("/api/auth/logout").set("Cookie", cookie);
    expect(out.status).toBe(204);
    expect(sessionCookie(out)).toMatch(/datahub_session=;/);         // cookie cleared in the browser
    // Even a copy of the old cookie no longer works.
    expect((await request(app).get("/api/auth/me").set("Cookie", cookie)).status).toBe(401);
    expect((await request(app).post("/api/auth/logout")).status).toBe(204);    // idempotent, no session needed
  });

  it("rejects an expired session", async () => {
    const res = await login(USERS.spare);
    const cookie = sessionCookie(res)!.split(";")[0]!;
    await owner.query(
      "UPDATE user_sessions SET created_at = now() - interval '9 hours', expires_at = now() - interval '1 hour' " +
      "WHERE user_id = 'U005' AND revoked_at IS NULL");
    expect((await request(app).get("/api/auth/me").set("Cookie", cookie)).status).toBe(401);
  });

  it("refuses an inactive account and ends its existing sessions", async () => {
    const agent = await signedIn(app, "william.gonzalez");
    await owner.query("UPDATE users SET is_active = false WHERE username = 'william.gonzalez'");
    try {
      expect((await agent.get("/api/auth/me")).status).toBe(401);
      expect((await login("william.gonzalez")).status).toBe(401);
      expect((await auditRows("LOGIN_FAILED", "U006")).map((r) => r.details.reason)).toContain("INACTIVE");
    } finally {
      await owner.query("UPDATE users SET is_active = true WHERE username = 'william.gonzalez'");
    }
  });
});

describe("account lockout", () => {
  it(`locks the account for ${LOCKOUT_MINUTES} minutes after ${MAX_FAILED_LOGINS} failed logins`, async () => {
    for (let i = 0; i < MAX_FAILED_LOGINS; i++) {
      expect((await login(USERS.lockoutVictim, `wrong-password-${i}`)).status).toBe(401);
    }
    // Now even the correct password is refused, with the same generic answer.
    const locked = await login(USERS.lockoutVictim);
    expect(locked.status).toBe(401);
    expect(locked.body.error.code).toBe("INVALID_CREDENTIALS");

    const { rows: [u] } = await owner.query<{ minutes: number }>(
      "SELECT round(extract(epoch FROM locked_until - now()) / 60)::int AS minutes FROM users WHERE user_id = 'U004'");
    expect(u!.minutes).toBe(LOCKOUT_MINUTES);
    expect(await auditRows("ACCOUNT_LOCKED", "U004")).toHaveLength(1);
    expect((await auditRows("LOGIN_FAILED", "U004")).map((r) => r.details.reason))
      .toEqual([...Array(MAX_FAILED_LOGINS).fill("BAD_PASSWORD"), "LOCKED"]);

    // When the lock has expired, the correct password works again and the counter is reset.
    await owner.query("UPDATE users SET locked_until = now() - interval '1 second' WHERE user_id = 'U004'");
    expect((await login(USERS.lockoutVictim)).status).toBe(200);
    const { rows: [after] } = await owner.query<{ failed_login_count: number; locked_until: Date | null }>(
      "SELECT failed_login_count, locked_until FROM users WHERE user_id = 'U004'");
    expect(after).toEqual({ failed_login_count: 0, locked_until: null });
  });
});

describe("request hardening (CSRF and input)", () => {
  it("refuses state-changing requests from a foreign browser origin", async () => {
    const evil = await login(USERS.business).set("Origin", "https://evil.example");
    expect(evil.status).toBe(403);
    expect(evil.body.error.code).toBe("FORBIDDEN_ORIGIN");
    const crossSite = await login(USERS.business).set("Sec-Fetch-Site", "cross-site");
    expect(crossSite.status).toBe(403);
    expect((await login(USERS.business).set("Origin", "http://127.0.0.1:5173")).status).toBe(200);
  });

  it("accepts only a small, strict JSON body for login", async () => {
    const form = await request(app).post("/api/auth/login").type("form")
      .send(`username=${USERS.business}&password=${TEST_PASSWORD}`);
    expect(form.status).toBe(415);
    const malformed = await request(app).post("/api/auth/login").set("Content-Type", "application/json").send("{bad");
    expect(malformed.status).toBe(400);
    const extra = await request(app).post("/api/auth/login")
      .send({ username: USERS.business, password: TEST_PASSWORD, role: "ADMINISTRATOR" });
    expect(extra.status).toBe(400);
    const huge = await request(app).post("/api/auth/login").send({ username: "x", password: "p".repeat(20_000) });
    expect(huge.status).toBe(413);
  });
});

describe("role-based visibility through real sessions (ADR-009, ADR-028)", () => {
  it.each([
    [USERS.business, false],
    [USERS.engineer, true],
    [USERS.governance, true],
    [USERS.admin, true],
  ])("%s sees RESTRICTED definitions: %s", async (username, visible) => {
    const agent = await signedIn(app, username);
    const res = await agent.get("/api/search").query({ type: "COLUMN", sensitivity: "RESTRICTED", pageSize: 100 });
    expect(res.status).toBe(200);
    const items = res.body.items as SearchItem[];
    expect(items.length).toBeGreaterThan(0);
    expect(items.every((i) => (i.businessDefinition !== null) === visible)).toBe(true);
  });
});

describe("audit trail", () => {
  it("records successful and failed logins with the actor", async () => {
    await login(USERS.governance);
    expect((await auditRows("LOGIN_SUCCEEDED", "U010")).length).toBeGreaterThan(0);

    await login("ghost.user", "whatever-password");
    await login("Pa$$w0rd!", "whatever-password");      // looks like a password typed into the username field
    const anonymous = (await auditRows("LOGIN_FAILED", null)).map((r) => r.details);
    expect(anonymous).toContainEqual(expect.objectContaining({ reason: "UNKNOWN_USER", username: "ghost.user" }));
    expect(anonymous).toContainEqual(expect.objectContaining({ reason: "UNKNOWN_USER", username: null }));
  });

  it("cannot be changed or deleted, even by the table owner", async () => {
    await expect(owner.query("UPDATE audit_logs SET action = 'TAMPERED'")).rejects.toThrow(/append-only/);
    await expect(owner.query("DELETE FROM audit_logs")).rejects.toThrow(/append-only/);
    await expect(owner.query("TRUNCATE audit_logs")).rejects.toThrow(/append-only/);
  });
});
