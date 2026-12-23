import { existsSync } from "node:fs";
import { resolve } from "node:path";

export const REPO_ROOT = resolve(__dirname, "..");      // e2e/ is loaded as CommonJS by Playwright

/** Settings from the git-ignored .env, and the E2E database name (never the app or API-test database). */
export function e2eEnv(): { env: NodeJS.ProcessEnv; e2eDb: string } {
  const dotenv = resolve(REPO_ROOT, ".env");
  if (existsSync(dotenv)) process.loadEnvFile(dotenv);
  const env = process.env;
  const e2eDb = env.POSTGRES_E2E_DB?.trim() || "datahub_e2e";
  if (e2eDb === env.POSTGRES_DB || e2eDb === env.POSTGRES_TEST_DB) {
    throw new Error("POSTGRES_E2E_DB must differ from POSTGRES_DB and POSTGRES_TEST_DB (E2E set-up wipes it)");
  }
  return { env, e2eDb };
}
