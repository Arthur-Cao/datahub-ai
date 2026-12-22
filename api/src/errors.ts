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
          message: "invalid query parameters",
          details: err.issues.map((i) => ({ field: i.path.join(".") || null, message: i.message })),
        },
      });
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
