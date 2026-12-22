/**
 * Mock answerer (Phase 8a, ADR-033) -- [Simulated] stand-in for an LLM: deterministic, extractive, citation-first.
 *
 * It only ever uses the chunks it is given, which retrieval has already filtered by the viewer's permissions, so it
 * cannot reveal anything the viewer may not read; it has no access to SQL, tools or metadata writes.
 *   - top score below MIN_SCORE                         -> NO_ANSWER ("not in the metadata you can access")
 *   - relevant chunks (within MARGIN of the top) span
 *     at least CLARIFY_TABLES different tables          -> CLARIFY (lists the candidate tables)
 *   - otherwise                                         -> ANSWER (definitions of up to 3 relevant objects, cited)
 * Parameters were chosen on the dev split of dataset F only (scripts/rag-eval.ts --tune), never on the test split.
 */
export interface RetrievedChunk {
  objectType: "TABLE" | "COLUMN";
  fullName: string;
  tableFullName: string;
  businessName: string | null;
  businessDefinition: string | null;
  restricted: boolean;
  score: number;
}

export interface AnswerParams { minScore: number; margin: number; clarifyTables: number }
/** Tuned for the mock embedding (Phase 8a). */
export const DEFAULT_PARAMS: AnswerParams = { minScore: 0.425, margin: 0.16, clarifyTables: 3 };
/** Tuned for all-MiniLM-L6-v2 (Phase 8b), on the dev split only. */
export const LOCAL_MODEL_PARAMS: AnswerParams = { minScore: 0.425, margin: 0.16, clarifyTables: 4 };
export const MAX_CITATIONS = 3;
export const MAX_CANDIDATES = 5;

export type Behaviour = "ANSWER" | "CLARIFY" | "NO_ANSWER";

export interface Citation {
  ref: number; objectType: "TABLE" | "COLUMN"; fullName: string; tableFullName: string; businessName: string | null;
  score: number;
}

export interface AssistantAnswer { behaviour: Behaviour; answer: string; citations: Citation[] }

const NOT_FOUND = "I could not find this in the catalog metadata you have access to. Try different words, or browse "
  + "the catalog.";

const label = (c: RetrievedChunk) => c.businessName ?? c.fullName.split(".").at(-1)!;
const cite = (c: RetrievedChunk, ref: number): Citation => ({
  ref, objectType: c.objectType, fullName: c.fullName, tableFullName: c.tableFullName, businessName: c.businessName,
  score: Math.round(c.score * 1000) / 1000,
});

export function answerFrom(chunks: RetrievedChunk[], params: AnswerParams = DEFAULT_PARAMS): AssistantAnswer {
  const top = chunks[0];
  if (!top || top.score < params.minScore) return { behaviour: "NO_ANSWER", answer: NOT_FOUND, citations: [] };

  const floor = Math.max(params.minScore, top.score - params.margin);
  const relevant = chunks.filter((c) => c.score >= floor);
  const bestPerTable = new Map<string, RetrievedChunk>();
  for (const c of relevant) if (!bestPerTable.has(c.tableFullName)) bestPerTable.set(c.tableFullName, c);

  if (bestPerTable.size >= params.clarifyTables) {
    const candidates = [...bestPerTable.values()].slice(0, MAX_CANDIDATES);
    const lines = candidates.map((c, i) => `[${i + 1}] ${c.tableFullName}${c.objectType === "COLUMN"
      ? ` (column ${c.fullName.split(".").at(-1)})` : ""}`);
    return {
      behaviour: "CLARIFY",
      answer: ["Your question matches several tables. Which one do you mean?", ...lines].join("\n"),
      citations: candidates.map((c, i) => cite(c, i + 1)),
    };
  }

  const cited = relevant.slice(0, MAX_CITATIONS);
  const lines = cited.map((c, i) => `[${i + 1}] ${label(c)} (${c.fullName}): `
    + (c.businessDefinition ?? "no approved definition yet."));
  return { behaviour: "ANSWER", answer: lines.join("\n"), citations: cited.map((c, i) => cite(c, i + 1)) };
}
