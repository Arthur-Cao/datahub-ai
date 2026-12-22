import type { Express } from "express";
import request from "supertest";
import { expect } from "vitest";
import { loadConfig, loadDotEnv } from "../src/config.js";
import { createDatabase, type Database } from "../src/db.js";
import { TEST_PASSWORD } from "./constants.js";

export { TEST_PASSWORD };

/** Synthetic users from sample_data/users.csv, one per role (plus spares for destructive tests). */
export const USERS = {
  business: "jill.rhodes",          // U003, Business User
  engineer: "danielle.johnson",     // U001, Data Engineer
  governance: "linda.wolfe",        // U010, Data Governance Officer
  admin: "matthew.moore",           // U011, Administrator
  lockoutVictim: "patricia.miller", // U004, Business User
  spare: "robert.robinson",         // U005, Business User
} as const;

function testDbName(): string {
  loadDotEnv();
  return process.env.POSTGRES_TEST_DB?.trim() || "datahub_test";
}

/** The seeded test database, connected as the least-privilege API role (like production). */
export function testDb(): Database {
  return createDatabase(loadConfig({ ...process.env, POSTGRES_DB: testDbName() }).db);
}

/** The test database as its OWNER: only for test assertions and arranging state (e.g. expiring a session). */
export function ownerDb(): Database {
  const env = process.env;
  return createDatabase({ host: env.POSTGRES_HOST ?? "127.0.0.1", port: Number(env.POSTGRES_PORT ?? 5432),
                          database: testDbName(), user: env.POSTGRES_USER!, password: env.POSTGRES_PASSWORD! });
}

/** A supertest agent (keeps cookies) signed in as `username`. */
export async function signedIn(app: Express, username: string) {
  const agent = request.agent(app);
  const res = await agent.post("/api/auth/login").send({ username, password: TEST_PASSWORD });
  expect(res.status).toBe(200);
  return agent;
}

export const N_TABLES = 16;
export const N_COLUMNS = 233;
