import cookieParser from "cookie-parser";
import express, { type Express } from "express";
import helmet from "helmet";
import { activityRouter } from "./activity/routes.js";
import { type Embedder, mockEmbedder } from "./assistant/embedder.js";
import { assistantRouter } from "./assistant/routes.js";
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
}

export function createApp({ db, auth = DEFAULT_AUTH, log = defaultLog, refresher, popularCacheMs,
                            embedder = mockEmbedder }: AppOptions): Express {
  const searchRefresher = refresher ?? new SearchRefresher(db, log);
  const app = express();
  app.disable("x-powered-by");
  app.use(helmet());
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
  app.use("/api", assistantRouter(db, embedder));
  app.use("/api", (_req, res) => {
    res.status(404).json({ error: { code: "NOT_FOUND", message: "unknown endpoint" } });
  });
  app.use(errorHandler((msg, err) => log(msg, err)));
  return app;
}

function defaultLog(msg: string, err?: unknown): void {
  if (err) console.error(msg, err);
  else console.log(msg);
}
