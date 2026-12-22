/** /api/auth: login, logout and the current user. */
import { Router, type CookieOptions } from "express";
import { z } from "zod";
import type { AuthConfig } from "../config.js";
import type { Database } from "../db.js";
import { HttpError } from "../errors.js";
import { permissionsOf, viewerFor, type AuthUser } from "../viewer.js";
import { currentUser, requireJson, SESSION_COOKIE, sessionToken } from "./middleware.js";
import { login, logout } from "./service.js";

const loginBody = z.object({
  username: z.string().trim().toLowerCase().min(1).max(64),
  password: z.string().min(1).max(256),
}).strict();

/** What the UI may know about the signed-in user (no email, no hash, no lockout state). */
export function publicUser(user: AuthUser) {
  return { ...user, canSeeRestricted: viewerFor(user.role).canSeeRestricted, permissions: permissionsOf(user.role) };
}

export function authRouter(db: Database, config: AuthConfig): Router {
  const r = Router();
  const cookie: CookieOptions = { httpOnly: true, sameSite: "strict", secure: config.cookieSecure, path: "/" };

  r.post("/login", requireJson, async (req, res) => {
    const { username, password } = loginBody.parse(req.body);
    const result = await login(db, username, password, config.sessionTtlHours, { ip: req.ip });
    if (!result.ok) throw new HttpError(401, "INVALID_CREDENTIALS", "Invalid username or password");
    res.cookie(SESSION_COOKIE, result.token, { ...cookie, maxAge: config.sessionTtlHours * 3_600_000 });
    res.json({ user: publicUser(result.user) });
  });

  r.post("/logout", async (req, res) => {
    await logout(db, sessionToken(req), { ip: req.ip });
    res.clearCookie(SESSION_COOKIE, cookie);
    res.status(204).end();
  });

  r.get("/me", (_req, res) => {
    res.json({ user: publicUser(currentUser(res)) });
  });

  return r;
}
