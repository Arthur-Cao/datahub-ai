"""Local sentence-embedding model (Phase 8b, ADR-034): all-MiniLM-L6-v2 run with ONNX Runtime, no network at run time.

The model files are downloaded once from a pinned Hugging Face revision and verified by SHA-256
(`python -m datahub_ai rag model download`); they live in the git-ignored `models/` folder. The pipeline matches the
model's sentence-transformers configuration: WordPiece tokens (max 256) -> transformer -> mean pooling over real
tokens (attention mask) -> L2 normalisation. The API embeds questions with the same files in TypeScript
(`api/src/assistant/localModel.ts`); `tests/fixtures/local_embedding_vectors.json` keeps the two in step.
"""

from __future__ import annotations

import hashlib
import os
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np

REPO = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
LOCAL_MODEL = "all-MiniLM-L6-v2@1110a24"      # value stored in metadata_chunks.embedding_model
MAX_TOKENS = 256                               # sentence-transformers max_seq_length for this model
BATCH_SIZE = 32


@dataclass(frozen=True)
class ModelFile:
    name: str           # local file name
    remote: str         # path in the Hugging Face repository
    sha256: str
    size: int


FILES = (
    ModelFile("model.onnx", "onnx/model.onnx",
              "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452", 90_405_214),
    ModelFile("tokenizer.json", "tokenizer.json",
              "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037", 466_247),
    ModelFile("tokenizer_config.json", "tokenizer_config.json",
              "acb92769e8195aabd29b7b2137a9e6d6e25c476a4f15aa4355c233426c61576b", 350),
)


class ModelNotAvailable(RuntimeError):
    """The model files are missing or do not match their pinned checksums."""


def default_model_dir() -> Path:
    configured = os.environ.get("EMBEDDING_MODEL_DIR", "").strip()
    return Path(configured) if configured else Path(__file__).resolve().parents[2] / "models" / "all-MiniLM-L6-v2"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def verify_model(model_dir: Path) -> list[str]:
    """Problems with the model files (empty list = all present and matching)."""
    problems = []
    for f in FILES:
        path = model_dir / f.name
        if not path.is_file():
            problems.append(f"{f.name}: missing")
        elif path.stat().st_size != f.size or _sha256(path) != f.sha256:
            problems.append(f"{f.name}: checksum mismatch")
    return problems


def download_model(model_dir: Path, *, opener=urllib.request.urlopen) -> list[str]:
    """Download the pinned files that are missing or wrong; returns the names downloaded. Verifies before keeping."""
    model_dir.mkdir(parents=True, exist_ok=True)
    fetched = []
    for f in FILES:
        target = model_dir / f.name
        if target.is_file() and target.stat().st_size == f.size and _sha256(target) == f.sha256:
            continue
        part = target.with_name(target.name + ".part")
        url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{f.remote}"
        with opener(url, timeout=60) as response, part.open("wb") as out:
            while block := response.read(1 << 20):
                out.write(block)
        if part.stat().st_size != f.size or _sha256(part) != f.sha256:
            part.unlink()
            raise ModelNotAvailable(f"{f.name}: downloaded file does not match the pinned checksum")
        part.replace(target)
        fetched.append(f.name)
    return fetched


class LocalEmbedder:
    """Loads the verified model once; `embed_batch` returns one unit-length 384-float vector per text."""

    def __init__(self, model_dir: Path | None = None):
        import onnxruntime as ort                      # imported lazily: the mock path needs neither library
        from tokenizers import Tokenizer

        model_dir = model_dir or default_model_dir()
        problems = verify_model(model_dir)
        if problems:
            raise ModelNotAvailable(f"model files in {model_dir}: {'; '.join(problems)}. "
                                    "Run: python -m datahub_ai rag model download")
        self.tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=MAX_TOKENS)
        self.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")       # pad to the longest text of a batch
        options = ort.SessionOptions()
        options.log_severity_level = 3
        self.session = ort.InferenceSession(str(model_dir / "model.onnx"), options,
                                            providers=["CPUExecutionProvider"])

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for start in range(0, len(texts), BATCH_SIZE):
            encodings = self.tokenizer.encode_batch(texts[start:start + BATCH_SIZE])
            ids = np.array([e.ids for e in encodings], dtype=np.int64)
            mask = np.array([e.attention_mask for e in encodings], dtype=np.int64)
            types = np.array([e.type_ids for e in encodings], dtype=np.int64)
            hidden = self.session.run(None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": types})[0]
            weights = mask[:, :, None].astype(np.float32)
            pooled = (hidden * weights).sum(axis=1) / np.clip(weights.sum(axis=1), 1e-9, None)
            pooled /= np.clip(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12, None)
            out.extend(pooled.astype(np.float64).tolist())
        return out
