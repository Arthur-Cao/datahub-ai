/**
 * Evaluate the optional local LLM (Phase 8c, ADR-038) on dataset F.
 *
 *   npm run llm:eval -w api                                  every question the extractive answerer ANSWERs
 *   npm run llm:eval -w api -- --model llama3.2:3b --limit 5 --split dev --show --json
 *
 * Runs the real retrieval (as the question's role, permission filter in SQL), the real answerer, and the real
 * generateAnswer() against Ollama at OLLAMA_URL, one question at a time. Measures per model: status counts (OK /
 * REJECTED with the rule / TIMEOUT / UNAVAILABLE), latency p50/p95, prompt and output tokens per second, and leaks: a
 * role without restricted access whose prompt or generated text contains a restricted column or definition (must be 0).
 * One warm-up call (model load) is not counted. Nothing is written to the database. Connects as the API role.
 */
import { answerFrom } from "../src/assistant/answerer.js";
import { embedderFor } from "../src/assistant/embedder.js";
import { loadQuestions, restrictedFacts, retrieveAll, splitOf } from "../src/assistant/evaluation.js";
import { buildPrompt, generateAnswer, ollamaLlm, type Generation } from "../src/assistant/llm.js";
import { loadConfig, loadDotEnv } from "../src/config.js";
import { createDatabase } from "../src/db.js";
import { viewerFor } from "../src/viewer.js";

loadDotEnv();
const argv = process.argv.slice(2);
const flag = (name: string) => argv.includes(name);
const option = (name: string) => { const i = argv.indexOf(name); return i >= 0 ? argv[i + 1] : undefined; };

const config = loadConfig();
const model = option("--model") ?? config.assistant.llm.model;
const limit = Number(option("--limit") ?? Infinity);
const splitFilter = option("--split") ?? "all";
const timeoutMs = Number(option("--timeout") ?? config.assistant.llm.timeoutMs);
const db = createDatabase(config.db);
const embedder = embedderFor(config.assistant.embeddingProvider, config.assistant.modelDir);
const llm = ollamaLlm(config.assistant.llm.url, model);

const percentile = (xs: number[], p: number) => {
  if (xs.length === 0) return null;
  const s = [...xs].sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.ceil((p / 100) * s.length) - 1)]!;
};
const rate = (tokens: number, ms: number) => (ms > 0 ? +(tokens / (ms / 1000)).toFixed(1) : null);

interface Row { id: string; split: string; role: string; citations: number; leak: boolean; generation: Generation }

async function main() {
  const questions = loadQuestions();
  const split = splitOf(questions);
  const facts = await restrictedFacts(db);
  const retrieved = (await retrieveAll(db, embedder, questions))
    .filter((r) => splitFilter === "all" || split.get(r.question.question_id) === splitFilter);
  const answerable = retrieved
    .map((r) => ({ ...r, result: answerFrom(r.chunks, embedder.answerParams) }))
    .filter((r) => r.result.behaviour === "ANSWER")
    .slice(0, limit);
  if (answerable.length === 0) throw new Error("no ANSWER questions to evaluate");

  const warm = answerable[0]!;
  const warmUp = await generateAnswer(llm, warm.question.question, warm.chunks, warm.result.citations, 300_000);
  if (warmUp.status === "UNAVAILABLE") throw new Error(`Ollama is not reachable at ${config.assistant.llm.url}`);
  console.error(`warm-up (model load): ${warmUp.ms} ms, status ${warmUp.status}`);

  const rows: Row[] = [];
  for (const r of answerable) {
    const generation = await generateAnswer(llm, r.question.question, r.chunks, r.result.citations, timeoutMs);
    const canSee = viewerFor(r.role).canSeeRestricted;
    const prompt = buildPrompt(r.question.question, r.chunks, r.result.citations);
    const exposed = (text: string) => [...facts.columns].some((c) => text.includes(c))
      || facts.definitions.some((d) => text.includes(d));
    const leak = !canSee && (exposed(prompt) || exposed(generation.text ?? ""));
    rows.push({ id: r.question.question_id, split: split.get(r.question.question_id)!, role: r.role,
                citations: r.result.citations.length, leak, generation });
    console.error(`${r.question.question_id}: ${generation.status} ${generation.ms} ms${generation.reason ? ` (${generation.reason})` : ""}`);
  }

  const summarise = (subset: Row[]) => {
    const gens = subset.map((r) => r.generation);
    const sum = (f: (g: Generation) => number | undefined) => gens.reduce((acc, g) => acc + (f(g) ?? 0), 0);
    const statuses = Object.fromEntries(["OK", "REJECTED", "TIMEOUT", "UNAVAILABLE", "BUSY"]
      .map((st) => [st, gens.filter((g) => g.status === st).length]));
    const reasons: Record<string, number> = {};
    for (const g of gens) if (g.status === "REJECTED") reasons[g.reason!] = (reasons[g.reason!] ?? 0) + 1;
    const completed = gens.filter((g) => g.status === "OK" || g.status === "REJECTED");
    return {
      questions: subset.length, statuses, okRate: subset.length ? +(statuses.OK! / subset.length).toFixed(3) : null,
      rejectReasons: reasons,
      latencyMs: { p50: percentile(completed.map((g) => g.ms), 50), p95: percentile(completed.map((g) => g.ms), 95),
                   max: completed.length ? Math.max(...completed.map((g) => g.ms)) : null },
      promptTokensPerS: rate(sum((g) => g.promptTokens), sum((g) => g.promptMs)),
      outputTokensPerS: rate(sum((g) => g.outputTokens), sum((g) => g.outputMs)),
      meanPromptTokens: completed.length ? Math.round(sum((g) => g.promptTokens) / completed.length) : null,
      meanOutputTokens: completed.length ? Math.round(sum((g) => g.outputTokens) / completed.length) : null,
      leaks: subset.filter((r) => r.leak).length,
    };
  };
  const summary = {
    model, embedding: embedder.model, split: splitFilter, timeoutMs, ...summarise(rows),
    bySplit: { dev: summarise(rows.filter((r) => r.split === "dev")), test: summarise(rows.filter((r) => r.split === "test")) },
  };

  if (flag("--json")) {
    console.log(JSON.stringify({ summary, rows: flag("--show") ? rows : undefined }, null, 2));
    return;
  }
  console.log(JSON.stringify(summary, null, 2));
  if (flag("--show")) {
    for (const r of rows) {
      console.log(`\n## ${r.id} (${r.split}, ${r.role}) ${r.generation.status} ${r.generation.ms} ms`
                  + `${r.generation.reason ? ` -- ${r.generation.reason}` : ""}`);
      if (r.generation.text) console.log(r.generation.text);
    }
  }
}

main().catch((e: unknown) => {
  console.error(e instanceof Error ? e.message : e);
  process.exitCode = 1;
}).finally(() => db.end());
