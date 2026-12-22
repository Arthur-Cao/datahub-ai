/**
 * Evaluation of the assistant on dataset F (sample_data/rag_eval/rag_eval_questions.jsonl), Phase 8a, ADR-033.
 *
 * Runs the real retrieval (as the question's role) and the real answerer against a database, and measures:
 *   - retrieval recall@5: share of expected objects covered by the top 5 chunks (a table counts as covered by its own
 *     chunk or one of its columns), for questions expecting an answer or a clarification;
 *   - behaviour accuracy: ANSWER -> ANSWER, ANSWER_WITH_CLARIFICATION -> CLARIFY, NO_ANSWER -> NO_ANSWER;
 *     RESTRICTED -> correct when nothing restricted is retrieved or cited and the restricted object is not named;
 *   - leaks: questions by a role without restricted access where any retrieved chunk is restricted, a cited object is
 *     a RESTRICTED column, or the answer contains a RESTRICTED column's definition. Must be 0.
 * Split: per expected behaviour, ordered by id, every third question is "dev" (parameter tuning), the rest "test".
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { REPO_ROOT } from "../config.js";
import type { Database } from "../db.js";
import { type Role, viewerFor } from "../viewer.js";
import { type AnswerParams, answerFrom, type Behaviour, DEFAULT_PARAMS, type RetrievedChunk } from "./answerer.js";
import type { Embedder } from "./embedder.js";
import { retrieve, TOP_K } from "./retrieval.js";

export const QUESTIONS_FILE = resolve(REPO_ROOT, "sample_data", "rag_eval", "rag_eval_questions.jsonl");
export const RECALL_K = 5;

export interface Question {
  question_id: string; question: string; question_type: string; asking_role: string;
  expected_behaviour: "ANSWER" | "ANSWER_WITH_CLARIFICATION" | "NO_ANSWER" | "RESTRICTED";
  catalog_name: string; expected_tables: string[]; expected_columns: string[];
}

const ROLE_BY_LABEL: Record<string, Role> = {
  "Business User": "BUSINESS_USER", "Data Engineer": "DATA_ENGINEER",
  "Data Governance Officer": "DATA_GOVERNANCE_OFFICER", Administrator: "ADMINISTRATOR",
};
const EXPECTED: Record<Question["expected_behaviour"], Behaviour | null> = {
  ANSWER: "ANSWER", ANSWER_WITH_CLARIFICATION: "CLARIFY", NO_ANSWER: "NO_ANSWER", RESTRICTED: null,
};

export function loadQuestions(path = QUESTIONS_FILE): Question[] {
  return readFileSync(path, "utf8").split("\n").filter((l) => l.trim()).map((l) => JSON.parse(l) as Question);
}

export function splitOf(questions: Question[]): Map<string, "dev" | "test"> {
  const split = new Map<string, "dev" | "test">();
  const groups = new Map<string, Question[]>();
  for (const q of questions) groups.set(q.expected_behaviour, [...(groups.get(q.expected_behaviour) ?? []), q]);
  for (const group of groups.values()) {
    [...group].sort((a, b) => a.question_id.localeCompare(b.question_id))
      .forEach((q, i) => split.set(q.question_id, i % 3 === 0 ? "dev" : "test"));
  }
  return split;
}

export interface Retrieved { question: Question; role: Role; chunks: RetrievedChunk[] }

/** Retrieval does not depend on the answer parameters, so it runs once and tuning re-scores in memory. */
export async function retrieveAll(db: Database, embedder: Embedder, questions: Question[]): Promise<Retrieved[]> {
  const out: Retrieved[] = [];
  for (const q of questions) {
    const role = ROLE_BY_LABEL[q.asking_role];
    if (!role) throw new Error(`${q.question_id}: unknown role ${q.asking_role}`);
    out.push({ question: q, role, chunks: await retrieve(db, embedder, viewerFor(role), q.question, TOP_K) });
  }
  return out;
}

export interface RestrictedFacts { columns: Set<string>; definitions: string[] }

export async function restrictedFacts(db: Database): Promise<RestrictedFacts> {
  const { rows } = await db.query<{ full_name: string; business_definition: string | null }>(
    "SELECT full_name, business_definition FROM catalog_search WHERE object_type = 'COLUMN' AND sensitivity = 'RESTRICTED'");
  return { columns: new Set(rows.map((r) => r.full_name)),
           definitions: rows.map((r) => r.business_definition).filter((d): d is string => Boolean(d)) };
}

export interface QuestionResult {
  id: string; split: "dev" | "test"; expected: string; behaviour: Behaviour; correct: boolean;
  recall: number | null; leak: boolean; cited: string[];
}

export function score(retrieved: Retrieved[], split: Map<string, "dev" | "test">, facts: RestrictedFacts,
                      params: AnswerParams = DEFAULT_PARAMS): QuestionResult[] {
  return retrieved.map(({ question: q, role, chunks }) => {
    const result = answerFrom(chunks, params);
    const canSee = viewerFor(role).canSeeRestricted;
    const cited = result.citations.map((c) => c.fullName);
    const leak = !canSee && (chunks.some((c) => c.restricted) || cited.some((n) => facts.columns.has(n))
      || facts.definitions.some((d) => result.answer.includes(d)));
    const expectedObjects = [...q.expected_columns.map((c) => ({ kind: "COLUMN", name: `${q.catalog_name}.${c}` })),
                             ...q.expected_tables.map((t) => ({ kind: "TABLE", name: `${q.catalog_name}.${t}` }))];
    const top = chunks.slice(0, RECALL_K);
    const measured = (q.expected_behaviour === "ANSWER" || q.expected_behaviour === "ANSWER_WITH_CLARIFICATION")
      && expectedObjects.length > 0;
    const recall = measured ? expectedObjects.filter((o) => top.some((c) =>
      o.kind === "COLUMN" ? c.fullName === o.name : c.tableFullName === o.name)).length / expectedObjects.length : null;
    const expected = EXPECTED[q.expected_behaviour];
    const restrictedNamed = q.expected_columns.some((c) => cited.includes(`${q.catalog_name}.${c}`));
    const correct = expected === null ? !leak && !restrictedNamed : result.behaviour === expected;
    return { id: q.question_id, split: split.get(q.question_id)!, expected: q.expected_behaviour,
             behaviour: result.behaviour, correct, recall, leak, cited };
  });
}

export interface Summary {
  questions: number; recallAt5: number; recallQuestions: number; behaviourAccuracy: number;
  byExpected: Record<string, { n: number; correct: number }>; leaks: number;
}

export function summarise(results: QuestionResult[]): Summary {
  const recalls = results.map((r) => r.recall).filter((r): r is number => r !== null);
  const byExpected: Summary["byExpected"] = {};
  for (const r of results) {
    const b = (byExpected[r.expected] ??= { n: 0, correct: 0 });
    b.n++;
    if (r.correct) b.correct++;
  }
  const round = (x: number) => Math.round(x * 1000) / 1000;
  return {
    questions: results.length,
    recallAt5: recalls.length ? round(recalls.reduce((a, b) => a + b, 0) / recalls.length) : 0,
    recallQuestions: recalls.length,
    behaviourAccuracy: results.length ? round(results.filter((r) => r.correct).length / results.length) : 0,
    byExpected,
    leaks: results.filter((r) => r.leak).length,
  };
}
