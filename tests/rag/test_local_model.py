"""Local embedding model (Phase 8b, ADR-034): download safety (no network), checksums, and, when the model files are
present, the pipeline and the shared fixture used by the TypeScript embedder."""

from __future__ import annotations

import hashlib
import io
import json
import math
from pathlib import Path

import pytest

from datahub_ai.rag import EmbeddingConfigError, embedder_from_env
from datahub_ai.rag import local_model
from datahub_ai.rag.local_model import LOCAL_MODEL, ModelFile, ModelNotAvailable, download_model, verify_model

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "local_embedding_vectors.json"
MODEL_PRESENT = not verify_model(local_model.default_model_dir())
needs_model = pytest.mark.skipif(not MODEL_PRESENT,
                                 reason="local model not downloaded (python -m datahub_ai rag model download)")


def _fake_files(monkeypatch, content: bytes) -> None:
    monkeypatch.setattr(local_model, "FILES", (ModelFile("tiny.bin", "tiny.bin", hashlib.sha256(content).hexdigest(),
                                                         len(content)),))


def test_download_verifies_the_checksum_and_skips_files_already_correct(tmp_path, monkeypatch):
    content = b"pretend model weights"
    _fake_files(monkeypatch, content)
    urls = []

    def opener(url, timeout):
        urls.append(url)
        return io.BytesIO(content)

    assert download_model(tmp_path, opener=opener) == ["tiny.bin"]
    assert urls[0].startswith(f"https://huggingface.co/{local_model.REPO}/resolve/{local_model.REVISION}/")
    assert verify_model(tmp_path) == []
    assert download_model(tmp_path, opener=opener) == [] and len(urls) == 1      # already correct: not fetched again


def test_a_tampered_download_is_rejected_and_not_kept(tmp_path, monkeypatch):
    _fake_files(monkeypatch, b"the real bytes")
    with pytest.raises(ModelNotAvailable, match="does not match the pinned checksum"):
        download_model(tmp_path, opener=lambda url, timeout: io.BytesIO(b"something else!"))
    assert list(tmp_path.iterdir()) == []                                          # no file, no .part left behind


def test_verify_reports_missing_and_modified_files(tmp_path, monkeypatch):
    _fake_files(monkeypatch, b"abc")
    assert verify_model(tmp_path) == ["tiny.bin: missing"]
    (tmp_path / "tiny.bin").write_bytes(b"abd")
    assert verify_model(tmp_path) == ["tiny.bin: checksum mismatch"]


def test_local_provider_without_model_files_is_a_configuration_error(tmp_path, monkeypatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "local")
    monkeypatch.setenv("EMBEDDING_MODEL_DIR", str(tmp_path))
    with pytest.raises(EmbeddingConfigError, match="rag model download"):
        embedder_from_env()


@needs_model
def test_matches_the_shared_fixture_and_produces_unit_vectors():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert fixture["model"] == LOCAL_MODEL
    embedder = local_model.LocalEmbedder()
    vectors = embedder.embed_batch([c["text"] for c in fixture["cases"]])
    for case, vec in zip(fixture["cases"], vectors, strict=True):
        assert len(vec) == 384 and math.isclose(math.sqrt(sum(v * v for v in vec)), 1.0, rel_tol=1e-6)
        assert max(abs(a - b) for a, b in zip(vec, case["vector"], strict=True)) < 1e-5, case["text"][:40]


@needs_model
def test_batching_and_padding_do_not_change_a_vector():
    embedder = local_model.LocalEmbedder()
    alone = embedder.embed_batch(["refund amount"])[0]
    padded = embedder.embed_batch(["refund amount", "a much longer text " * 20])[0]
    assert max(abs(a - b) for a, b in zip(alone, padded, strict=True)) < 1e-5


@needs_model
def test_meaning_not_just_words():
    embedder = local_model.LocalEmbedder()
    client, customer, warehouse = embedder.embed_batch(["client", "customer", "warehouse capacity"])
    cos = lambda a, b: sum(x * y for x, y in zip(a, b))           # noqa: E731
    assert cos(client, customer) > 0.5 > cos(client, warehouse)
