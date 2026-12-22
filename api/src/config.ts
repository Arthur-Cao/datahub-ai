/**
 * API configuration from environment variables (the repository's git-ignored `.env` is loaded by `loadDotEnv`).
 * The API connects with the read-only login role (POSTGRES_API_USER), never with the database owner.
 * The password is never logged.
 */
import { existsSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { z } from "zod";

export const REPO_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");

const schema = z.object({
  POSTGRES_HOST: z.string().min(1).default("127.0.0.1"),
  POSTGRES_PORT: z.coerce.number().int().min(1).max(65535).default(5432),
  POSTGRES_DB: z.string().min(1),
  POSTGRES_API_USER: z.string().regex(/^[a-z_][a-z0-9_]{0,62}$/),
  POSTGRES_API_PASSWORD: z.string().min(16),
  API_HOST: z.string().min(1).default("127.0.0.1"),
  API_PORT: z.coerce.number().int().min(1).max(65535).default(3000),
});

export interface Config {
  db: { host: string; port: number; database: string; user: string; password: string };
  api: { host: string; port: number };
}

/** Load `<repo>/.env` if present. Variables already set in the environment take precedence. */
export function loadDotEnv(path = resolve(REPO_ROOT, ".env")): void {
  if (existsSync(path)) process.loadEnvFile(path);
}

export function loadConfig(env: NodeJS.ProcessEnv = process.env): Config {
  const parsed = schema.safeParse(env);
  if (!parsed.success) {
    // Name the variables only; never echo their values.
    const names = [...new Set(parsed.error.issues.map((i) => String(i.path[0])))].join(", ");
    throw new Error(`Invalid or missing configuration: ${names} (see .env.example)`);
  }
  const e = parsed.data;
  return {
    db: { host: e.POSTGRES_HOST, port: e.POSTGRES_PORT, database: e.POSTGRES_DB, user: e.POSTGRES_API_USER,
          password: e.POSTGRES_API_PASSWORD },
    api: { host: e.API_HOST, port: e.API_PORT },
  };
}
