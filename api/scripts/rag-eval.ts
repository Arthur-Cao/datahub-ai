/**
 * Evaluate the metadata assistant on dataset F (Phase 8a/8b, ADR-033/034).
 *
 *   npm run rag:eval -w api                 dev / test / all summaries + per-question table (POSTGRES_DB)
 *   npm run rag:eval -w api -- --tune       grid search of the answer parameters on the DEV split only
 *   npm run rag:eval -w api -- --json
 *
 * Uses EMBEDDING_PROVIDER (mock | local) like the API; the index must have been built with the same model
 * (`python -m datahub_ai rag index`). Connects as the API role.
 */
import type { AnswerParams } from "../src/assistant/answerer.js";
import { embedderFor } from "../src/assistant/embedder.js";
import { loadQuestions, restrictedFacts, retrieveAll, score, splitOf, summarise } from "../src/assistant/evaluation.js";
import { loadConfig, loadDotEnv } from "../src/config.js";
import { createDatabase } from "../src/db.js";

loadDotEnv();
const args = new Set(process.argv.slice(2));
const config = loadConfig();
const db = createDatabase(config.db);
const embedder = embedderFor(config.assistant.embeddingProvider, config.assistant.modelDir);

async function main() {
  const questions = loadQuestions();
  const split = splitOf(questions);
  const retrieved = await retrieveAll(db, embedder, questions);
  const facts = await restrictedFacts(db);

  if (args.has("--tune")) {
    const dev = retrieved.filter((r) => split.get(r.question.question_id) === "dev");
    const grid: Array<{ params: AnswerParams; accuracy: number; leaks: number }> = [];
    for (let minScore = 0.1; minScore <= 0.601; minScore += 0.025) {
      for (let margin = 0.02; margin <= 0.201; margin += 0.02) {
        for (const clarifyTables of [2, 3, 4]) {
          const params = { minScore: +minScore.toFixed(3), margin: +margin.toFixed(2), clarifyTables };
          const s = summarise(score(dev, split, facts, params));
          grid.push({ params, accuracy: s.behaviourAccuracy, leaks: s.leaks });
        }
      }
    }
    grid.sort((a, b) => b.accuracy - a.accuracy || a.params.minScore - b.params.minScore);
    console.log(`Model ${embedder.model}. Dev split: ${dev.length} questions. Best parameter sets (behaviour accuracy):`);
    for (const g of grid.slice(0, 10)) console.log(`  ${JSON.stringify(g.params)}  accuracy ${g.accuracy}  leaks ${g.leaks}`);
    // The plateau: every set with the best accuracy. Choose a point inside it, not at its edge.
    const best = grid.filter((g) => g.accuracy === grid[0]!.accuracy);
    for (const key of ["minScore", "margin", "clarifyTables"] as const) {
      const values = [...new Set(best.map((g) => g.params[key]))].sort((x, y) => x - y);
      console.log(`  plateau (${best.length} sets) ${key}: ${values.join(", ")}`);
    }
    return;
  }

  const results = score(retrieved, split, facts, embedder.answerParams);
  const summary = {
    model: embedder.model,
    params: embedder.answerParams,
    dev: summarise(results.filter((r) => r.split === "dev")),
    test: summarise(results.filter((r) => r.split === "test")),
    all: summarise(results),
  };
  if (args.has("--json")) {
    console.log(JSON.stringify({ ...summary, results }, null, 2));
    return;
  }
  console.log(`Model: ${embedder.model}. Parameters: ${JSON.stringify(embedder.answerParams)}\n`);
  console.log("| Split | Questions | Recall@5 (n) | Behaviour accuracy | Leaks |\n|---|---:|---:|---:|---:|");
  for (const [name, s] of Object.entries({ dev: summary.dev, test: summary.test, all: summary.all })) {
    console.log(`| ${name} | ${s.questions} | ${s.recallAt5} (${s.recallQuestions}) | ${s.behaviourAccuracy} | ${s.leaks} |`);
  }
  console.log("\n| Expected behaviour | n | correct (all) |\n|---|---:|---:|");
  for (const [k, v] of Object.entries(summary.all.byExpected)) console.log(`| ${k} | ${v.n} | ${v.correct} |`);
  console.log("\n| Id | Split | Expected | Got | Correct | Recall@5 | Cited |\n|---|---|---|---|---|---:|---|");
  for (const r of results) {
    console.log(`| ${r.id} | ${r.split} | ${r.expected} | ${r.behaviour} | ${r.correct ? "yes" : "no"} | `
      + `${r.recall === null ? "—" : r.recall.toFixed(2)} | ${r.cited.map((c) => c.split(".").slice(1).join(".")).join(", ")} |`);
  }
}

main().catch((e: unknown) => {
  console.error(e instanceof Error ? e.message : e);
  process.exitCode = 1;
}).finally(() => db.end());
