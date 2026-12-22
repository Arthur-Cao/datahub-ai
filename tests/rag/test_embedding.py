"""Mock embedding (Phase 8a): known hashes, tokenisation, normalisation, and the shared cross-language fixture."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from datahub_ai.rag import DIMENSIONS, MOCK_MODEL, fnv1a_32, mock_embed, to_pgvector, tokens

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "mock_embedding_vectors.json"


def test_fnv1a_known_values():
    assert fnv1a_32("") == 0x811C9DC5            # offset basis
    assert fnv1a_32("a") == 0xE40C292C           # published FNV-1a 32-bit test vector


def test_tokens_split_identifiers_drop_stop_words_and_fold_plurals():
    assert tokens("What is the business definition of order_amount?") == ["business", "definition", "order", "amount"]
    assert tokens("Refunds categories class addresses") == ["refund", "category", "class", "addresse"]
    assert tokens("Which table contains the data?") == []


def test_vectors_are_unit_length_and_deterministic():
    v = mock_embed("refund amount in local currency")
    assert len(v) == DIMENSIONS and math.isclose(math.sqrt(sum(x * x for x in v)), 1.0)
    assert v == mock_embed("refund amount in local currency")
    assert mock_embed("the of which") == [0.0] * DIMENSIONS


def test_shared_words_mean_higher_similarity():
    def cos(a, b):
        return sum(x * y for x, y in zip(mock_embed(a), mock_embed(b)))
    assert cos("refund amount", "Refund amount of the order") > cos("refund amount", "warehouse capacity")
    assert cos("refunds", "refund") == pytest.approx(1.0)       # plural folding


def test_matches_the_shared_fixture_used_by_the_typescript_embedder():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert fixture["model"] == MOCK_MODEL
    for text, expected in fixture["fnv1a"].items():
        assert fnv1a_32(text) == expected
    for case in fixture["cases"]:
        assert tokens(case["text"]) == case["tokens"]
        v = mock_embed(case["text"])
        assert {str(i): x for i, x in enumerate(v) if x != 0.0} == case["nonzero"], case["text"]


def test_pgvector_text_format():
    assert to_pgvector([0.5, -0.25, 0.0]) == "[0.5,-0.25,0.0]"
