import type { ErrorRequestHandler } from "express";
import { ZodError } from "zod";

export class HttpError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) {
    super(message);
  }
}

/**
 * Turn errors into a stable JSON shape. Client errors explain what was wrong; server errors never expose stack
 * traces, SQL or driver messages (they are logged server-side only).
 */
export function errorHandler(log: (msg: string, err: unknown) => void): ErrorRequestHandler {
  return (err, _req, res, _next) => {
    if (err instanceof ZodError) {
      res.status(400).json({
        error: {
          code: "INVALID_REQUEST",
          message: "invalid request parameters",
          details: err.issues.map((i) => ({ field: i.path.join(".") || null, message: i.message })),
        },
      });
      return;
    }
    // Malformed JSON body (from express.json): a client error, without echoing the body back.
    if (typeof err === "object" && err !== null && (err as { type?: string }).type === "entity.parse.failed") {
      res.status(400).json({ error: { code: "INVALID_REQUEST", message: "malformed JSON body" } });
      return;
    }
    if (typeof err === "object" && err !== null && (err as { type?: string }).type === "entity.too.large") {
      res.status(413).json({ error: { code: "PAYLOAD_TOO_LARGE", message: "request body too large" } });
      return;
    }
    if (err instanceof HttpError) {
      res.status(err.status).json({ error: { code: err.code, message: err.message } });
      return;
    }
    log("unhandled error", err);
    res.status(500).json({ error: { code: "INTERNAL_ERROR", message: "internal server error" } });
  };
}
