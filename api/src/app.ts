import { resolve } from "node:path";
import cookieParser from "cookie-parser";
import express, { type Express } from "express";
import helmet from "helmet";
import { activityRouter } from "./activity/routes.js";
import { type Embedder, mockEmbedder } from "./assistant/embedder.js";
import { assistantRouter, type LlmOptions } from "./assistant/routes.js";
import { authenticate, checkOrigin } from "./auth/middleware.js";
import { authRouter } from "./auth/routes.js";
import { type AuthConfig, DEFAULT_AUTH } from "./config.js";
import type { Database } from "./db.js";
import { errorHandler } from "./errors.js";
import { publishingRouter } from "./publishing/routes.js";
import { recommendationsRouter } from "./recommendations/routes.js";
import { catalogRouter } from "./routes.js";
import { workflowRouter } from "./workflow/routes.js";
import { SearchRefresher } from "./workflow/searchRefresher.js";

export interface AppOptions {
  db: Database;
  auth?: AuthConfig;
  /** Request/error logger; defaults to the console. Tests pass a no-op. */
  log?: (msg: string, err?: unknown) => void;
  /** Background refresher of the search view (tests pass their own to await it). */
  refresher?: SearchRefresher;
  /** How long "popular datasets" results are cached in memory (tests pass 0). */
  popularCacheMs?: number;
  /** Question embedder for the assistant; must match the model of the index (default: the Simulated mock). */
  embedder?: Embedder;
  /** Optional local LLM for /api/assistant/summarize (Phase 8c); absent = extractive answers only. */
  llm?: LlmOptions;
  /** Directory of the built UI (web/dist) to serve on the same origin; unset in development (Vite serves it). */
  webDistDir?: string;
}

export function createApp({ db, auth = DEFAULT_AUTH, log = defaultLog, refresher, popularCacheMs,
                            embedder = mockEmbedder, webDistDir, llm }: AppOptions): Express {
  const searchRefresher = refresher ?? new SearchRefresher(db, log);
  const app = express();
  app.disable("x-powered-by");
  // `upgrade-insecure-requests` only behind HTTPS: on plain http://127.0.0.1 (Docker Compose) it could make a browser
  // fetch the UI's own scripts over https and fail.
  app.use(helmet({ contentSecurityPolicy: { directives: { upgradeInsecureRequests: auth.cookieSecure ? [] : null } } }));
  app.use((req, res, next) => {
    const start = performance.now();
    const path = req.originalUrl.split("?")[0];   // no query string: search terms are not logged
    res.on("finish", () => log(`${req.method} ${path} ${res.statusCode} ${(performance.now() - start).toFixed(1)}ms`));
    next();
  });
  app.use("/api", checkOrigin(auth.allowedOrigins), express.json({ limit: "10kb" }), cookieParser(), authenticate(db));
  app.use("/api/auth", authRouter(db, auth));
  app.use("/api", catalogRouter(db));
  app.use("/api", workflowRouter(db, searchRefresher));
  app.use("/api", publishingRouter(db, searchRefresher));
  app.use("/api", activityRouter(db, { popularCacheMs }));
  app.use("/api", recommendationsRouter(db));
  app.use("/api", assistantRouter(db, embedder, llm));
  app.use("/api", (_req, res) => {
    res.status(404).json({ error: { code: "NOT_FOUND", message: "unknown endpoint" } });
  });
  if (webDistDir) serveWeb(app, resolve(webDistDir));
  app.use(errorHandler((msg, err) => log(msg, err)));
  return app;
}

/**
 * The built UI on the same origin as the API (Phase 9a, ADR-035): hashed assets are cached for a year, index.html is
 * never cached, and any other GET outside /api returns index.html so client-side routes (e.g. /tables/...) survive a
 * reload. /api is mounted first, so an unknown API path is still a JSON 404, never the HTML page.
 */
function serveWeb(app: Express, dir: string): void {
  app.use("/assets", express.static(resolve(dir, "assets"), { immutable: true, maxAge: "365d" }),
          (_req, res) => { res.status(404).end(); });    // a missing asset is a 404, not index.html
  app.use(express.static(dir, { index: false, maxAge: 0 }));
  app.get(/.*/, (_req, res) => {
    res.set("Cache-Control", "no-cache").sendFile(resolve(dir, "index.html"));
  });
}

function defaultLog(msg: string, err?: unknown): void {
  if (err) console.error(msg, err);
  else console.log(msg);
}
