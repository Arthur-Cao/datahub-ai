"""scrypt password hashes: format, verification, policy (ADR-027). No database needed."""

from __future__ import annotations

import pytest

from datahub_ai.auth import DEFAULT_COST, INSECURE_FAST_COST, ScryptCost, hash_password, verify_password

FAST = INSECURE_FAST_COST

# The same vector is verified by the Node.js API tests (api/test/auth.test.ts): both sides agree on the format.
VECTOR = "scrypt$1024$8$1$MDEyMzQ1Njc4OWFiY2RlZg==$xXt6EAFzAOlee5Hgl8R5+kLA6sDARjRcMGtm6fZJsa8="


def test_hash_round_trip_and_wrong_password():
    h = hash_password("correct horse battery", FAST)
    assert verify_password("correct horse battery", h)
    assert not verify_password("correct horse batterY", h)


def test_fixed_vector_shared_with_node():
    assert hash_password("correct horse battery", ScryptCost(1024, 8, 1), salt=b"0123456789abcdef") == VECTOR
    assert verify_password("correct horse battery", VECTOR)


def test_each_hash_has_its_own_salt():
    a, b = hash_password("same-password-1", FAST), hash_password("same-password-1", FAST)
    assert a != b and verify_password("same-password-1", a) and verify_password("same-password-1", b)


def test_cost_parameters_travel_with_the_hash():
    scheme, n, r, p, _salt, _key = hash_password("some-password-1", FAST).split("$")
    assert (scheme, int(n), int(r), int(p)) == ("scrypt", FAST.n, FAST.r, FAST.p)
    assert (DEFAULT_COST.n, DEFAULT_COST.r, DEFAULT_COST.p) == (2 ** 15, 8, 3)     # OWASP-equivalent setting


def test_unicode_passwords_are_hashed_as_utf8():
    h = hash_password("pässwörd-ünicode-✓", FAST)
    assert verify_password("pässwörd-ünicode-✓", h)
    assert not verify_password("passwort-unicode-✓", h)


@pytest.mark.parametrize("stored", [
    "", "plain-text", "md5$1024$8$1$c2FsdA==$a2V5", "scrypt$1000$8$1$c2FsdA==$" + "A" * 44,
    "scrypt$1024$8$1$not-base64!$" + "A" * 44, "scrypt$1024$8$1$c2FsdA==$c2hvcnQ=",
    "scrypt$2097152$8$1$c2FsdA==$" + "A" * 44,
])
def test_malformed_hashes_never_verify(stored):
    assert not verify_password("anything-at-all", stored)


@pytest.mark.parametrize("password, message", [("short", "at least 12"), ("x" * 257, "at most 256")])
def test_password_policy(password, message):
    with pytest.raises(ValueError, match=message):
        hash_password(password, FAST)
