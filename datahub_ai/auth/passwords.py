"""Password hashing with scrypt from the standard library (ADR-027).

Stored format (shared with the Node.js API, which verifies it with `crypto.scrypt`):

    scrypt$<N>$<r>$<p>$<salt, base64>$<derived key, base64>

The cost parameters travel with each hash, so they can be raised later without breaking old hashes.
DEFAULT_COST follows the OWASP Password Storage Cheat Sheet (N=2^15, r=8, p=3: 32 MiB, ~0.6 s here).
INSECURE_FAST_COST exists only to keep automated test setup fast; never use it for real accounts.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from dataclasses import dataclass

SALT_BYTES = 16
KEY_BYTES = 32
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256
_MAX_MEM = 128 * 1024 * 1024


@dataclass(frozen=True)
class ScryptCost:
    n: int
    r: int
    p: int

    def __post_init__(self) -> None:
        if self.n < 2 or self.n & (self.n - 1) or self.n > 2 ** 20:
            raise ValueError("scrypt N must be a power of two between 2 and 2^20")
        if not (1 <= self.r <= 32 and 1 <= self.p <= 16):
            raise ValueError("scrypt r must be 1..32 and p 1..16")


DEFAULT_COST = ScryptCost(n=2 ** 15, r=8, p=3)
INSECURE_FAST_COST = ScryptCost(n=2 ** 10, r=8, p=1)


def check_password_policy(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"passwords must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(f"passwords must be at most {MAX_PASSWORD_LENGTH} characters")


def _derive(password: str, salt: bytes, cost: ScryptCost) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=cost.n, r=cost.r, p=cost.p, maxmem=_MAX_MEM,
                          dklen=KEY_BYTES)


def hash_password(password: str, cost: ScryptCost = DEFAULT_COST, *, salt: bytes | None = None) -> str:
    """Hash with a fresh random salt (`salt` is only for fixed test vectors)."""
    check_password_policy(password)
    salt = os.urandom(SALT_BYTES) if salt is None else salt
    key = _derive(password, salt, cost)
    b64 = lambda b: base64.b64encode(b).decode("ascii")     # noqa: E731
    return f"scrypt${cost.n}${cost.r}${cost.p}${b64(salt)}${b64(key)}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time comparison; a malformed stored hash never verifies."""
    try:
        scheme, n, r, p, salt_b64, key_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        cost = ScryptCost(int(n), int(r), int(p))
        salt, key = base64.b64decode(salt_b64, validate=True), base64.b64decode(key_b64, validate=True)
    except (ValueError, TypeError):
        return False
    if len(key) != KEY_BYTES or len(password) > MAX_PASSWORD_LENGTH:
        return False
    return hmac.compare_digest(_derive(password, salt, cost), key)
