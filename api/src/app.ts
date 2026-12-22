import express, { type Express } from "express";
import helmet from "helmet";
import type { Queryable } from "./db.js";
import { errorHandler } from "./errors.js";
import { apiRouter } from "./routes.js";
import { anonymousBusinessUser, type ViewerResolver } from "./viewer.js";

export interface AppOptions {
  db: Queryable;
  resolveViewer?: ViewerResolver;
  /** Request/error logger; defaults to the console. Tests pass a no-op. */
  log?: (msg: string, err?: unknown) => void;
}

export function createApp({ db, resolveViewer = anonymousBusinessUser, log = defaultLog }: AppOptions): Express {
  const app = express();
  app.disable("x-powered-by");
  app.use(helmet());
  app.use((req, res, next) => {
    const start = performance.now();
    const path = req.originalUrl.split("?")[0];   // no query string: search terms are not logged
    res.on("finish", () => log(`${req.method} ${path} ${res.statusCode} ${(performance.now() - start).toFixed(1)}ms`));
    next();
  });
  app.use("/api", apiRouter(db, resolveViewer));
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
