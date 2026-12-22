/**
 * Question embedders (ADR-033/034). The API must embed questions with the same model that `rag index` used for the
 * chunks; retrieval only compares vectors of chunks whose `embedding_model` equals `Embedder.model`.
 */
import { type AnswerParams, DEFAULT_PARAMS, LOCAL_MODEL_PARAMS } from "./answerer.js";
import { mockEmbed, MOCK_MODEL } from "./embedding.js";
import { DEFAULT_MODEL_DIR, LOCAL_MODEL, LocalModel } from "./localModel.js";

export interface Embedder {
  /** Stored in metadata_chunks.embedding_model by the indexer. */
  readonly model: string;
  /** Human-readable kind, returned to the client and shown in the UI. */
  readonly label: string;
  /** null = nothing to search for (e.g. only stop words). */
  embed(text: string): Promise<number[] | null>;
  /** Answerer thresholds tuned for this model's score distribution (on the dataset-F dev split only). */
  readonly answerParams: AnswerParams;
}

export const mockEmbedder: Embedder = {
  model: MOCK_MODEL,
  label: "Simulated lexical embedding",
  answerParams: DEFAULT_PARAMS,
  embed: async (text) => {
    const vec = mockEmbed(text);
    return vec.some((v) => v !== 0) ? vec : null;
  },
};

/** Loads the model on first use (single flight); a failed load is retried on the next question. */
export function localEmbedder(dir = DEFAULT_MODEL_DIR): Embedder {
  let loading: Promise<LocalModel> | null = null;
  return {
    model: LOCAL_MODEL,
    label: "Local sentence-embedding model",
    answerParams: LOCAL_MODEL_PARAMS,
    embed: async (text) => {
      loading ??= LocalModel.load(dir).catch((e: unknown) => {
        loading = null;
        throw e;
      });
      return (await loading).embed(text);
    },
  };
}

export function embedderFor(provider: "mock" | "local", modelDir?: string): Embedder {
  return provider === "local" ? localEmbedder(modelDir) : mockEmbedder;
}
