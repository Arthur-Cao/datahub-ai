/**
 * Request-level authentication and CSRF defence.
 *
 * `authenticate` turns the session cookie into `res.locals.user` (or nothing); `requireUser` rejects anonymous
 * requests with 401; `requirePermission` rejects with 403. `currentViewer` is the ONLY way routes learn who is
 * asking -- headers such as X-Role are never read.
 *
 * CSRF: the cookie is SameSite=Strict, so browsers do not send it on cross-site requests; in addition, state-changing
 * requests from a browser origin that is not allowed are refused, and JSON bodies are required (an HTML form cannot
 * send application/json without a CORS preflight, which this API never grants).
 */
import type { NextFunction, Request, RequestHandler, Response } from "express";
import type { Queryable } from "../db.js";
import { HttpError } from "../errors.js";
import { can, type AuthUser, type Permission, type Viewer, viewerFor } from "../viewer.js";
import { userForToken } from "./service.js";

export const SESSION_COOKIE = "datahub_session";

declare global {
  // eslint-disable-next-line @typescript-eslint/no-namespace
  namespace Express {
    interface Locals {
      user?: AuthUser;
    }
  }
}

export function sessionToken(req: Request): string | undefined {
  const value: unknown = req.cookies?.[SESSION_COOKIE];
  return typeof value === "string" ? value : undefined;
}

export function authenticate(db: Queryable): RequestHandler {
  return async (req, res, next) => {
    const user = await userForToken(db, sessionToken(req));
    if (user) res.locals.user = user;
    next();
  };
}

export function requireUser(_req: Request, res: Response, next: NextFunction): void {
  if (!res.locals.user) throw new HttpError(401, "UNAUTHENTICATED", "sign in required");
  next();
}

export function requirePermission(permission: Permission): RequestHandler {
  return (_req, res, next) => {
    const user = res.locals.user;
    if (!user) throw new HttpError(401, "UNAUTHENTICATED", "sign in required");
    if (!can(user.role, permission)) throw new HttpError(403, "FORBIDDEN", "your role does not allow this action");
    next();
  };
}

export function currentUser(res: Response): AuthUser {
  const user = res.locals.user;
  if (!user) throw new HttpError(401, "UNAUTHENTICATED", "sign in required");
  return user;
}

export function currentViewer(res: Response): Viewer {
  return viewerFor(currentUser(res).role);
}

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

export function checkOrigin(allowedOrigins: readonly string[]): RequestHandler {
  return (req, _res, next) => {
    if (SAFE_METHODS.has(req.method)) return next();
    const origin = req.get("origin");
    // No Origin header: not a browser cross-site request (curl, server-to-server, tests). SameSite still applies.
    if (origin && !allowedOrigins.includes(origin)) {
      throw new HttpError(403, "FORBIDDEN_ORIGIN", "cross-origin request refused");
    }
    if (req.get("sec-fetch-site") === "cross-site") {
      throw new HttpError(403, "FORBIDDEN_ORIGIN", "cross-origin request refused");
    }
    next();
  };
}

export function requireJson(req: Request, _res: Response, next: NextFunction): void {
  if (!req.is("application/json")) throw new HttpError(415, "UNSUPPORTED_MEDIA_TYPE", "send application/json");
  next();
}
