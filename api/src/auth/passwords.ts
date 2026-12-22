/**
 * Verify scrypt password hashes written by the Python CLI (datahub_ai/auth/passwords.py, ADR-027):
 *
 *   scrypt$<N>$<r>$<p>$<salt, base64>$<key, base64>
 *
 * The API never creates passwords; `hashPassword` exists for the dummy hash and for tests.
 */
import { randomBytes, scrypt as scryptCb, timingSafeEqual, type ScryptOptions } from "node:crypto";

const KEY_BYTES = 32;
const MAX_PASSWORD_LENGTH = 256;
const MAX_MEM = 128 * 1024 * 1024;
export const DEFAULT_COST = { N: 2 ** 15, r: 8, p: 3 };

function scrypt(password: string, salt: Buffer, options: ScryptOptions): Promise<Buffer> {
  return new Promise((resolve, reject) =>
    // A JS string is hashed as UTF-8, exactly like `password.encode("utf-8")` in the Python CLI.
    scryptCb(password, salt, KEY_BYTES, { ...options, maxmem: MAX_MEM },
      (err, key) => (err ? reject(err) : resolve(key))));
}

function parse(stored: string): { N: number; r: number; p: number; salt: Buffer; key: Buffer } | null {
  const parts = stored.split("$");
  if (parts.length !== 6 || parts[0] !== "scrypt") return null;
  const [N, r, p] = parts.slice(1, 4).map(Number) as [number, number, number];
  const ok = Number.isInteger(N) && N >= 2 && N <= 2 ** 20 && (N & (N - 1)) === 0
    && Number.isInteger(r) && r >= 1 && r <= 32 && Number.isInteger(p) && p >= 1 && p <= 16;
  const b64 = /^[A-Za-z0-9+/]+={0,2}$/;
  if (!ok || !b64.test(parts[4]!) || !b64.test(parts[5]!)) return null;
  const key = Buffer.from(parts[5]!, "base64");
  return key.length === KEY_BYTES ? { N, r, p, salt: Buffer.from(parts[4]!, "base64"), key } : null;
}

/** Constant-time comparison; a malformed stored hash never verifies. */
export async function verifyPassword(password: string, stored: string): Promise<boolean> {
  const h = parse(stored);
  if (!h || password.length > MAX_PASSWORD_LENGTH) return false;
  const key = await scrypt(password, h.salt, { N: h.N, r: h.r, p: h.p });
  return timingSafeEqual(key, h.key);
}

export async function hashPassword(password: string, cost = DEFAULT_COST): Promise<string> {
  const salt = randomBytes(16);
  const key = await scrypt(password, salt, cost);
  return `scrypt$${cost.N}$${cost.r}$${cost.p}$${salt.toString("base64")}$${key.toString("base64")}`;
}

/**
 * A hash of a random password with the default cost. Verifying against it when the username does not exist makes
 * "unknown user" take as long as "wrong password", so response times do not reveal which usernames exist.
 */
let dummy: Promise<string> | undefined;
export function dummyHash(): Promise<string> {
  dummy ??= hashPassword(randomBytes(24).toString("base64"));
  return dummy;
}
