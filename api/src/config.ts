/**
 * API configuration from environment variables (the repository's git-ignored `.env` is loaded by `loadDotEnv`).
 * The API connects with its least-privilege login role (POSTGRES_API_USER), never with the database owner.
 * The password is never logged.
 */
import { existsSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { z } from "zod";
import { assertLocalUrl } from "./assistant/llm.js";

export const REPO_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");

const schema = z.object({
  POSTGRES_HOST: z.string().min(1).default("127.0.0.1"),
  POSTGRES_PORT: z.coerce.number().int().min(1).max(65535).default(5432),
  POSTGRES_DB: z.string().min(1),
  POSTGRES_API_USER: z.string().regex(/^[a-z_][a-z0-9_]{0,62}$/),
  POSTGRES_API_PASSWORD: z.string().min(16),
  API_HOST: z.string().min(1).default("127.0.0.1"),
  API_PORT: z.coerce.number().int().min(1).max(65535).default(3000),
  SESSION_TTL_HOURS: z.coerce.number().min(0.25).max(24).default(8),
  SESSION_COOKIE_SECURE: z.enum(["true", "false"]).default("false"),
  ALLOWED_ORIGINS: z.string().default("http://127.0.0.1:5173,http://localhost:5173"),
  // Phase 8: mock (Simulated) or local (all-MiniLM-L6-v2, ADR-034) embeddings; the answerer is still the mock.
  // Anything else fails at start-up instead of at the first question.
  EMBEDDING_PROVIDER: z.enum(["mock", "local"]).default("mock"),
  EMBEDDING_MODEL_DIR: z.string().trim().optional(),
  // Phase 8c (ADR-038): optional local LLM through Ollama on this machine; mock = extractive answers only.
  LLM_PROVIDER: z.enum(["mock", "ollama"]).default("mock"),
  LLM_MODEL: z.string().trim().optional().transform((m) => m || "qwen2.5:1.5b-instruct"),   // empty = default
  OLLAMA_URL: z.string().trim().default("http://127.0.0.1:11434").refine((u) => {
    try { assertLocalUrl(u); return true; } catch { return false; }
  }, "must be an http(s) URL on this machine"),
  LLM_TIMEOUT_MS: z.coerce.number().int().min(1000).max(300_000).default(60_000),
  // Phase 9a: serve the built UI (web/dist) from the API, same origin (set in the Docker image; unset in development).
  WEB_DIST_DIR: z.string().trim().optional(),
});

export interface AuthConfig {
  /** Absolute session lifetime. */
  sessionTtlHours: number;
  /** Set the cookie's Secure flag (HTTPS only). */
  cookieSecure: boolean;
  /** Browser origins allowed to send state-changing requests (CSRF defence). */
  allowedOrigins: string[];
}

export const DEFAULT_AUTH: AuthConfig = {
  sessionTtlHours: 8,
  cookieSecure: false,
  allowedOrigins: ["http://127.0.0.1:5173", "http://localhost:5173"],
};

export interface Config {
  db: { host: string; port: number; database: string; user: string; password: string };
  api: { host: string; port: number; webDistDir?: string };
  auth: AuthConfig;
  assistant: {
    embeddingProvider: "mock" | "local"; modelDir?: string;
    llm: { provider: "mock" | "ollama"; model: string; url: string; timeoutMs: number };
  };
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
    api: { host: e.API_HOST, port: e.API_PORT, webDistDir: e.WEB_DIST_DIR || undefined },
    auth: {
      sessionTtlHours: e.SESSION_TTL_HOURS,
      cookieSecure: e.SESSION_COOKIE_SECURE === "true",
      allowedOrigins: e.ALLOWED_ORIGINS.split(",").map((o) => o.trim()).filter(Boolean),
    },
    assistant: {
      embeddingProvider: e.EMBEDDING_PROVIDER, modelDir: e.EMBEDDING_MODEL_DIR || undefined,
      llm: { provider: e.LLM_PROVIDER, model: e.LLM_MODEL, url: e.OLLAMA_URL, timeoutMs: e.LLM_TIMEOUT_MS },
    },
  };
}
