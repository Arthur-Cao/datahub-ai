"""Embedding providers for the metadata assistant (Phase 8a, ADR-033).

Only `mock` exists in 8a: a deterministic **feature-hashing** embedding, [Simulated] — it captures shared words and
word fragments (lexical similarity), not meaning. A real local model is planned for Phase 8b.

The algorithm is implemented twice — here (indexing) and in api/src/assistant/embedding.ts (questions) — and both
must produce the same vector for the same text; tests compare them with tests/fixtures/mock_embedding_vectors.json.

    1. lower-case; tokens = runs of [a-z0-9] (so `order_amount` -> `order`, `amount`); drop stop words and 1-char
       tokens; light plural folding (`ies` -> `y`, trailing `s` removed unless `ss`, tokens longer than 3);
    2. features: the word (weight 1.0) and the character trigrams of `^word$` (weight 0.3 each);
    3. FNV-1a 32-bit hash of the feature's UTF-8 bytes; index = hash mod 384; sign = - if the top bit is set;
    4. sum, then L2-normalise (an empty text gives the zero vector).
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Callable

DIMENSIONS = 384
MOCK_MODEL = "mock-hash-384-v1"
WORD_WEIGHT = 1.0
TRIGRAM_WEIGHT = 0.3

STOP_WORDS = frozenset("""
a about all an and any are as at be by can could do does for from give has have how i in is it its me my
of on or show tell that the their there these this to us we what when where which who why will with would you your
table tables column columns field fields data dataset datasets information info find contain contains containing
stored store kept keep located list lists get see look
""".split())

_TOKEN = re.compile(r"[a-z0-9]+")
_FNV_OFFSET = 0x811C9DC5
_FNV_PRIME = 0x01000193


def fnv1a_32(text: str) -> int:
    h = _FNV_OFFSET
    for byte in text.encode("utf-8"):
        h ^= byte
        h = (h * _FNV_PRIME) & 0xFFFFFFFF
    return h


def _fold(token: str) -> str:
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def tokens(text: str) -> list[str]:
    out = []
    for raw in _TOKEN.findall(text.lower()):
        if len(raw) < 2 or raw in STOP_WORDS:
            continue
        token = _fold(raw)
        if token not in STOP_WORDS:
            out.append(token)
    return out


def mock_embed(text: str) -> list[float]:
    vec = [0.0] * DIMENSIONS
    for token in tokens(text):
        features = [(f"w:{token}", WORD_WEIGHT)]
        padded = f"^{token}$"
        features += [(f"g:{padded[i:i + 3]}", TRIGRAM_WEIGHT) for i in range(len(padded) - 2)]
        for feature, weight in features:
            h = fnv1a_32(feature)
            vec[h % DIMENSIONS] += -weight if h & 0x80000000 else weight
    # A plain loop, not sum(): since Python 3.12 sum() of floats is compensated, which JavaScript's reduce is not,
    # and the two implementations must agree bit for bit.
    total = 0.0
    for v in vec:
        total += v * v
    norm = math.sqrt(total)
    return [v / norm for v in vec] if norm > 0 else vec


class EmbeddingConfigError(Exception):
    pass


def mock_embed_batch(texts: list[str]) -> list[list[float]]:
    return [mock_embed(t) for t in texts]


def embedder_from_env() -> tuple[str, Callable[[list[str]], list[list[float]]]]:
    """(model name, batch embed function) from EMBEDDING_PROVIDER: `mock` (Simulated) or `local` (Phase 8b)."""
    provider = os.environ.get("EMBEDDING_PROVIDER", "mock").strip().lower()
    if provider == "mock":
        return MOCK_MODEL, mock_embed_batch
    if provider == "local":
        from .local_model import LOCAL_MODEL, LocalEmbedder, ModelNotAvailable
        try:
            return LOCAL_MODEL, LocalEmbedder().embed_batch
        except ModelNotAvailable as e:
            raise EmbeddingConfigError(str(e)) from e
    raise EmbeddingConfigError(f"EMBEDDING_PROVIDER={provider!r} is not supported; use 'mock' or 'local'")


def to_pgvector(vec: list[float]) -> str:
    """pgvector's text input format, e.g. '[0.1,0.2]' (bound as a parameter and cast with ::vector)."""
    return "[" + ",".join(repr(round(v, 8)) for v in vec) + "]"
