/**
 * Rebuild the E2E database the way production data is produced: by the Python jobs (as api/test/global-setup.ts).
 *
 *   reset schema -> db migrate -> db create-api-role -> sync (simulated UC, temporary snapshot) -> definitions import
 *   -> users load (cheap hash, E2E password) -> hr load -> sample activity -> recommendations generate -> rag index
 *
 * Uses POSTGRES_E2E_DB (default datahub_e2e), never the application or API-test database. Needs the PostgreSQL
 * container and the Python venv. Run by `npm run test:e2e` before Playwright starts: Playwright launches its
 * webServer before any globalSetup, and the API must find the database ready.
 */
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import pg from "pg";
import { E2E_PASSWORD } from "./constants";
import { e2eEnv, REPO_ROOT } from "./env";

async function prepare(): Promise<void> {
  const { env, e2eDb } = e2eEnv();
  const owner = { host: env.POSTGRES_HOST, port: Number(env.POSTGRES_PORT ?? 5432), user: env.POSTGRES_USER,
                  password: env.POSTGRES_PASSWORD };
  const admin = new pg.Client({ ...owner, database: env.POSTGRES_DB });
  await admin.connect();
  try {
    const exists = await admin.query("SELECT 1 FROM pg_database WHERE datname = $1", [e2eDb]);
    if (exists.rowCount === 0) await admin.query(`CREATE DATABASE ${pg.escapeIdentifier(e2eDb)}`);
  } finally {
    await admin.end();
  }
  const reset = new pg.Client({ ...owner, database: e2eDb });
  await reset.connect();
  try {
    await reset.query("DROP SCHEMA IF EXISTS public CASCADE");
    await reset.query("CREATE SCHEMA public");
  } finally {
    await reset.end();
  }

  const python = resolve(REPO_ROOT, process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python");
  const tmp = mkdtempSync(join(tmpdir(), "datahub-e2e-"));
  const snapshot = join(tmp, "uc.json");
  const run = (...args: string[]) => execFileSync(python, args, {
    cwd: REPO_ROOT, env: { ...env, POSTGRES_DB: e2eDb, DEMO_USER_PASSWORD: E2E_PASSWORD, EMBEDDING_PROVIDER: "mock" },
    stdio: "pipe" });
  const cli = (...args: string[]) => run("-m", "datahub_ai", "--mock-snapshot", snapshot, ...args);

  run("-m", "scripts.metadata.init_mock_uc", "--path", snapshot, "--force");
  cli("db", "migrate");
  cli("db", "create-api-role");
  cli("sync", "--mode", "full");
  cli("definitions", "import", "sample_data/data_dictionary.xlsx");
  cli("users", "load", "sample_data/users.csv", "--insecure-fast-hash");
  cli("hr", "load", "sample_data/hr_employees.csv");
  cli("activity", "load-sample", "sample_data/user_activity.csv");
  cli("recommendations", "generate");
  cli("rag", "index");
  rmSync(tmp, { recursive: true, force: true });
}

prepare().then(() => console.log("E2E database ready"), (e: unknown) => {
  console.error("E2E database preparation failed:", e instanceof Error ? e.message : e);
  process.exit(1);
});
