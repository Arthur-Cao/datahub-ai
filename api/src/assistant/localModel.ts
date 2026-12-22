/**
 * Local sentence-embedding model for questions (Phase 8b, ADR-034): all-MiniLM-L6-v2 with ONNX Runtime, in process.
 *
 * Same files and pipeline as datahub_ai/rag/local_model.py, which embedded the indexed chunks: WordPiece tokens
 * (max 256) -> transformer -> mean pooling over real tokens -> L2 normalisation. The two runtimes are not bit-identical
 * (different ONNX Runtime builds), so tests/fixtures/local_embedding_vectors.json is compared with a tolerance.
 * The files are verified against the pinned SHA-256 before loading; nothing is downloaded at run time.
 */
import { createHash } from "node:crypto";
import { createReadStream, existsSync, readFileSync, statSync } from "node:fs";
import { resolve } from "node:path";
import { Tokenizer } from "@huggingface/tokenizers";
import * as ort from "onnxruntime-node";
import { REPO_ROOT } from "../config.js";

export const LOCAL_MODEL = "all-MiniLM-L6-v2@1110a24";       // must equal LOCAL_MODEL in local_model.py
export const MAX_TOKENS = 256;
export const DEFAULT_MODEL_DIR = resolve(REPO_ROOT, "models", "all-MiniLM-L6-v2");

const FILES: Array<{ name: string; sha256: string; size: number }> = [
  { name: "model.onnx", sha256: "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452", size: 90_405_214 },
  { name: "tokenizer.json", sha256: "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037", size: 466_247 },
  { name: "tokenizer_config.json", sha256: "acb92769e8195aabd29b7b2137a9e6d6e25c476a4f15aa4355c233426c61576b", size: 350 },
];

async function sha256(path: string): Promise<string> {
  const hash = createHash("sha256");
  for await (const chunk of createReadStream(path)) hash.update(chunk as Buffer);
  return hash.digest("hex");
}

/** Problems with the model files (empty = all present and matching their pinned checksums). */
export async function verifyModel(dir: string): Promise<string[]> {
  const problems: string[] = [];
  for (const f of FILES) {
    const path = resolve(dir, f.name);
    if (!existsSync(path)) problems.push(`${f.name}: missing`);
    else if (statSync(path).size !== f.size || (await sha256(path)) !== f.sha256) problems.push(`${f.name}: checksum mismatch`);
  }
  return problems;
}

export class LocalModel {
  private constructor(private readonly tokenizer: Tokenizer, private readonly session: ort.InferenceSession) {}

  static async load(dir = DEFAULT_MODEL_DIR): Promise<LocalModel> {
    const problems = await verifyModel(dir);
    if (problems.length) {
      throw new Error(`model files in ${dir}: ${problems.join("; ")}. Run: python -m datahub_ai rag model download`);
    }
    const json = (name: string) => JSON.parse(readFileSync(resolve(dir, name), "utf8")) as Record<string, unknown>;
    const tokenizer = new Tokenizer(json("tokenizer.json"), json("tokenizer_config.json"));
    // One thread: a question is ~10 ms on one core, and ONNX Runtime's idle pool threads spin after each run,
    // taking the CPU PostgreSQL needs (measured: pgvector query p50 ~180 ms after an embedding with the default
    // pool, ~55 ms with one thread, 2-core host; docs/BENCHMARKS.md).
    const session = await ort.InferenceSession.create(resolve(dir, "model.onnx"), {
      executionProviders: ["cpu"], logSeverityLevel: 3, intraOpNumThreads: 1, interOpNumThreads: 1,
    });
    return new LocalModel(tokenizer, session);
  }

  /** One unit-length 384-float vector. A single text needs no padding, so the attention mask is all ones. */
  async embed(text: string): Promise<number[]> {
    const enc = this.tokenizer.encode(text, { truncation: true, max_length: MAX_TOKENS, return_token_type_ids: true });
    const n = enc.ids.length;
    const tensor = (values: number[]) => new ort.Tensor("int64", BigInt64Array.from(values, (v) => BigInt(v)), [1, n]);
    const outputs = await this.session.run({
      input_ids: tensor(enc.ids), attention_mask: tensor(enc.attention_mask), token_type_ids: tensor(enc.token_type_ids),
    });
    const hidden = outputs[this.session.outputNames[0]!]!;
    const [, seq, dims] = hidden.dims as [number, number, number];
    const data = hidden.data as Float32Array;
    const pooled = new Array<number>(dims).fill(0);
    let real = 0;
    for (let t = 0; t < seq; t++) {
      if (enc.attention_mask[t] !== 1) continue;
      real += 1;
      for (let d = 0; d < dims; d++) pooled[d]! += data[t * dims + d]!;
    }
    const mean = pooled.map((v) => v / Math.max(real, 1e-9));
    const norm = Math.sqrt(mean.reduce((s, v) => s + v * v, 0));
    return mean.map((v) => v / Math.max(norm, 1e-12));
  }
}
