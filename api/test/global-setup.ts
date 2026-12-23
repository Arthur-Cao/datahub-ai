/**
 * Prepare the shared test database exactly the way production data is produced: by the Python jobs.
 *
 *   reset schema (owner) -> db migrate -> db create-api-role -> sync --mode full (simulated UC)
 *   -> definitions import (baseline) -> definitions import (4 modified definitions => DRIFTED)
 *   -> users load (50 synthetic users, password TEST_PASSWORD, cheap hash parameters for speed) -> hr load -> rag index
 *
 * Uses POSTGRES_TEST_DB (never the application database). Needs the PostgreSQL container and the Python venv.
 * Do not run the Python and API test suites at the same time: both reset this database.
 */
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import pg from "pg";
import { loadDotEnv, REPO_ROOT } from "../src/config.js";
import { TEST_PASSWORD } from "./constants.js";

export default async function setup(): Promise<() => void> {
  loadDotEnv();
  const env = process.env;
  const testDb = env.POSTGRES_TEST_DB?.trim() || "datahub_test";
  if (testDb === env.POSTGRES_DB) throw new Error("POSTGRES_TEST_DB must differ from POSTGRES_DB (tests wipe it)");

  const owner = { host: env.POSTGRES_HOST, port: Number(env.POSTGRES_PORT ?? 5432), user: env.POSTGRES_USER,
                  password: env.POSTGRES_PASSWORD };
  const admin = new pg.Client({ ...owner, database: env.POSTGRES_DB });
  await admin.connect();
  try {
    const exists = await admin.query("SELECT 1 FROM pg_database WHERE datname = $1", [testDb]);
    if (exists.rowCount === 0) await admin.query(`CREATE DATABASE ${pg.escapeIdentifier(testDb)}`);
  } finally {
    await admin.end();
  }
  const reset = new pg.Client({ ...owner, database: testDb });
  await reset.connect();
  try {
    await reset.query("DROP SCHEMA IF EXISTS public CASCADE");
    await reset.query("CREATE SCHEMA public");
  } finally {
    await reset.end();
  }

  const python = resolve(REPO_ROOT, process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python");
  const tmp = mkdtempSync(join(tmpdir(), "datahub-api-test-"));
  const snapshot = join(tmp, "uc.json");
  const run = (...args: string[]) => execFileSync(python, args, {
    cwd: REPO_ROOT, env: { ...env, POSTGRES_DB: testDb, DEMO_USER_PASSWORD: TEST_PASSWORD }, stdio: "pipe" });

  run("-m", "scripts.metadata.init_mock_uc", "--path", snapshot, "--force");
  run("-m", "datahub_ai", "db", "migrate");
  run("-m", "datahub_ai", "db", "create-api-role");
  run("-m", "datahub_ai", "--mock-snapshot", snapshot, "sync", "--mode", "full");
  run("-m", "datahub_ai", "--mock-snapshot", snapshot, "definitions", "import", "sample_data/data_dictionary.xlsx");
  run("-m", "datahub_ai", "--mock-snapshot", snapshot, "definitions", "import",
      "sample_data/validation_cases/valid_modified_comments.xlsx");
  run("-m", "datahub_ai", "users", "load", "sample_data/users.csv", "--insecure-fast-hash");
  run("-m", "datahub_ai", "hr", "load", "sample_data/hr_employees.csv");
  run("-m", "datahub_ai", "rag", "index");

  return () => rmSync(tmp, { recursive: true, force: true });
}
