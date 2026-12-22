/**
 * Login, sessions and audit (ADR-026).
 *
 * - Sessions are server-side rows; the browser holds a 256-bit random token. Only SHA-256(token) is stored, so the
 *   table cannot be replayed as logins. Logout and password changes revoke immediately.
 * - Failed logins are counted per account; MAX_FAILED_LOGINS in a row lock it for LOCKOUT_MINUTES.
 * - Every outcome is written to the append-only `audit_logs` in the same transaction as the change it records.
 * - The caller always gets the same answer for unknown user, wrong password, locked or inactive account.
 */
import { createHash, randomBytes } from "node:crypto";
import type { Database, Queryable } from "../db.js";
import type { AuthUser, Role } from "../viewer.js";
import { dummyHash, verifyPassword } from "./passwords.js";

export const MAX_FAILED_LOGINS = 5;
export const LOCKOUT_MINUTES = 15;
const TOKEN_FORMAT = /^[A-Za-z0-9_-]{43}$/;        // 32 random bytes, base64url
const USERNAME_FORMAT = /^[a-z0-9][a-z0-9._-]{2,63}$/;

export interface RequestContext { ip?: string }

export function hashToken(token: string): Buffer {
  return createHash("sha256").update(token, "utf8").digest();
}

export async function audit(db: Queryable, action: string, actorUserId: string | null,
                            entity: { type?: string; id?: string }, details: Record<string, unknown> = {}) {
  await db.query(
    "INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details) VALUES ($1, $2, $3, $4, $5)",
    [actorUserId, action, entity.type ?? null, entity.id ?? null, JSON.stringify(details)]);
}

interface UserRow {
  user_id: string; username: string; department: string; role: Role; password_hash: string | null;
  is_active: boolean; locked: boolean;
}

const toUser = (r: { user_id: string; username: string; department: string; role: Role }): AuthUser =>
  ({ userId: r.user_id, username: r.username, department: r.department, role: r.role });

export type LoginResult = { ok: true; user: AuthUser; token: string } | { ok: false };

export async function login(db: Database, username: string, password: string, ttlHours: number,
                            ctx: RequestContext = {}): Promise<LoginResult> {
  const { rows } = await db.query<UserRow>(
    `SELECT user_id, username, department, role, password_hash, is_active,
            coalesce(locked_until > now(), false) AS locked
       FROM users WHERE username = $1`, [username]);
  const row = rows[0];
  // Always run scrypt once, so timing does not reveal whether the username exists.
  const passwordOk = await verifyPassword(password, row?.password_hash ?? await dummyHash());

  return db.transaction(async (tx) => {
    if (!row) {
      // Record the attempted name only if it looks like a username (never something like a pasted password).
      await audit(tx, "LOGIN_FAILED", null, { type: "USER" },
                  { reason: "UNKNOWN_USER", username: USERNAME_FORMAT.test(username) ? username : null, ip: ctx.ip });
      return { ok: false };
    }
    const entity = { type: "USER", id: row.user_id };
    if (!row.is_active || !row.password_hash) {
      await audit(tx, "LOGIN_FAILED", row.user_id, entity, { reason: "INACTIVE", ip: ctx.ip });
      return { ok: false };
    }
    if (row.locked) {
      await audit(tx, "LOGIN_FAILED", row.user_id, entity, { reason: "LOCKED", ip: ctx.ip });
      return { ok: false };
    }
    if (!passwordOk) {
      // One atomic UPDATE: concurrent failures cannot lose a count. All expressions see the old row values.
      const { rows: [r] } = await tx.query<{ locked: boolean }>(
        `UPDATE users SET
           failed_login_count = CASE WHEN failed_login_count + 1 >= $2 THEN 0 ELSE failed_login_count + 1 END,
           locked_until = CASE WHEN failed_login_count + 1 >= $2 THEN now() + make_interval(mins => $3)
                               ELSE locked_until END
         WHERE user_id = $1
         RETURNING coalesce(locked_until > now(), false) AS locked`,
        [row.user_id, MAX_FAILED_LOGINS, LOCKOUT_MINUTES]);
      await audit(tx, "LOGIN_FAILED", row.user_id, entity, { reason: "BAD_PASSWORD", ip: ctx.ip });
      if (r?.locked) await audit(tx, "ACCOUNT_LOCKED", row.user_id, entity, { minutes: LOCKOUT_MINUTES });
      return { ok: false };
    }

    await tx.query("UPDATE users SET failed_login_count = 0, locked_until = NULL, last_login_at = now() " +
                   "WHERE user_id = $1", [row.user_id]);
    const token = randomBytes(32).toString("base64url");
    const { rows: [s] } = await tx.query<{ session_id: string }>(
      `INSERT INTO user_sessions (token_hash, user_id, expires_at)
       VALUES ($1, $2, now() + make_interval(secs => $3)) RETURNING session_id`,
      [hashToken(token), row.user_id, Math.round(ttlHours * 3600)]);
    await audit(tx, "LOGIN_SUCCEEDED", row.user_id, entity, { sessionId: s!.session_id, ip: ctx.ip });
    return { ok: true, user: toUser(row), token };
  });
}

/** The user of a valid (known, unrevoked, unexpired) session, or null. Malformed tokens never reach the DB. */
export async function userForToken(db: Queryable, token: string | undefined): Promise<AuthUser | null> {
  if (!token || !TOKEN_FORMAT.test(token)) return null;
  const { rows } = await db.query<{ user_id: string; username: string; department: string; role: Role }>(
    `SELECT u.user_id, u.username, u.department, u.role
       FROM user_sessions s JOIN users u ON u.user_id = s.user_id
      WHERE s.token_hash = $1 AND s.revoked_at IS NULL AND s.expires_at > now() AND u.is_active`,
    [hashToken(token)]);
  return rows[0] ? toUser(rows[0]) : null;
}

export async function logout(db: Database, token: string | undefined, ctx: RequestContext = {}): Promise<void> {
  if (!token || !TOKEN_FORMAT.test(token)) return;
  await db.transaction(async (tx) => {
    const { rows } = await tx.query<{ user_id: string; session_id: string }>(
      `UPDATE user_sessions SET revoked_at = now()
        WHERE token_hash = $1 AND revoked_at IS NULL RETURNING user_id, session_id`, [hashToken(token)]);
    const r = rows[0];
    if (r) await audit(tx, "LOGOUT", r.user_id, { type: "USER", id: r.user_id }, { sessionId: r.session_id, ip: ctx.ip });
  });
}
