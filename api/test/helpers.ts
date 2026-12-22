import { loadConfig, loadDotEnv } from "../src/config.js";
import { createPool } from "../src/db.js";

/** A pool on the seeded test database, connected as the read-only API role (like production). */
export function testPool() {
  loadDotEnv();
  const testDb = process.env.POSTGRES_TEST_DB?.trim() || "datahub_test";
  return createPool(loadConfig({ ...process.env, POSTGRES_DB: testDb }).db);
}

export const N_TABLES = 16;
export const N_COLUMNS = 233;
