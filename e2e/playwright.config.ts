/**
 * Browser end-to-end tests (Phase 9b, ADR-036): Chromium against the production build -- the compiled API serving the
 * built UI on one origin, as in the Docker image -- on 127.0.0.1:3100 with its own database (POSTGRES_E2E_DB).
 *
 *   npm run test:e2e        (builds the API and the UI, prepares the database with e2e/prepare.ts, then runs this)
 */
import { defineConfig, devices } from "@playwright/test";
import { resolve } from "node:path";
import { BASE_URL, E2E_PORT } from "./constants";
import { e2eEnv, REPO_ROOT } from "./env";

const { env, e2eDb } = e2eEnv();

export default defineConfig({
  testDir: ".",
  testIgnore: "docs/**",           // README screenshots: npm run docs:screenshots
  outputDir: resolve(REPO_ROOT, "test-results"),
  // One worker, files in order: the specs share one database and the host has 2 cores.
  workers: 1,
  fullyParallel: false,
  retries: 0,                      // a flaky test should fail loudly, not be retried into green
  timeout: 30_000,
  expect: { timeout: 10_000 },
  reporter: [["list"], ["html", { outputFolder: resolve(REPO_ROOT, "playwright-report"), open: "never" }]],
  use: {
    baseURL: BASE_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: "node api/dist/server.js",
    cwd: REPO_ROOT,
    url: `${BASE_URL}/api/health`,
    reuseExistingServer: false,
    timeout: 60_000,
    stdout: "ignore",
    stderr: "pipe",
    env: {
      POSTGRES_HOST: env.POSTGRES_HOST ?? "127.0.0.1",
      POSTGRES_PORT: env.POSTGRES_PORT ?? "5432",
      POSTGRES_DB: e2eDb,
      POSTGRES_API_USER: env.POSTGRES_API_USER ?? "",
      POSTGRES_API_PASSWORD: env.POSTGRES_API_PASSWORD ?? "",
      API_HOST: "127.0.0.1",
      API_PORT: String(E2E_PORT),
      WEB_DIST_DIR: resolve(REPO_ROOT, "web", "dist"),
      ALLOWED_ORIGINS: BASE_URL,
      EMBEDDING_PROVIDER: "mock",
      PATH: env.PATH ?? "",
    },
  },
});
