/**
 * Search latency benchmark (NFR1: catalog search p95 < 300 ms locally) -- ADR-025; Phase 6 adds the activity reads.
 *
 * Prerequisite: python -m scripts.bench.seed_bench_db   (~50,000 objects in POSTGRES_BENCH_DB)
 * Run:          npm run bench
 *
 * Starts the real Express app on an ephemeral 127.0.0.1 port, connected as the API role, signs in once as the bench
 * user (a Business User created by the seed script, password DEMO_USER_PASSWORD) and measures end-to-end HTTP latency
 * (session lookup + routing + validation + SQL + JSON) for a fixed mix of scenarios, sequentially.
 * The whole run is repeated with index scans disabled for the session (`enable_indexscan/bitmapscan = off`), which
 * shows what the indexes contribute without dropping them. EXPLAIN ANALYZE of one search is printed for both.
 */
import type { AddressInfo } from "node:net";
import { createApp } from "../src/app.js";
import { embedderFor } from "../src/assistant/embedder.js";
import { loadConfig, loadDotEnv } from "../src/config.js";
import { createDatabase, createPool } from "../src/db.js";
import { buildSearchQueries } from "../src/queries/catalog.js";
import { viewerFor } from "../src/viewer.js";

const ROUNDS = Number(process.env.BENCH_ROUNDS ?? 60);   // each round runs every scenario once
const WARMUP_ROUNDS = 5;

loadDotEnv();
const benchDb = process.env.POSTGRES_BENCH_DB?.trim() || "datahub_bench";
const config = loadConfig({ ...process.env, POSTGRES_DB: benchDb });
// EMBEDDING_PROVIDER=local measures the real model (the bench index must be built with it).
const embedder = embedderFor(config.assistant.embeddingProvider, config.assistant.modelDir);
const BENCH_USER = "bench.reader";          // created by scripts/bench/seed_bench_db.py

interface Mode { name: string; pgOptions?: string }
const MODES: Mode[] = [
  { name: "with indexes" },
  { name: "index scans disabled", pgOptions: "-c enable_indexscan=off -c enable_bitmapscan=off" },
];

function percentile(sorted: number[], p: number): number {
  const i = Math.min(sorted.length - 1, Math.ceil((p / 100) * sorted.length) - 1);
  return sorted[Math.max(0, i)] ?? NaN;
}

/** [name, path] is a GET; [name, path, body] a POST with a JSON body. */
type Scenario = [string, string, unknown?];

async function runMode(mode: Mode, scenarios: Scenario[]) {
  const pool = createDatabase(config.db, { pgOptions: mode.pgOptions });
  const app = createApp({ db: pool, log: () => {}, embedder });
  const server = app.listen(0, "127.0.0.1");
  await new Promise<void>((r) => server.once("listening", () => r()));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  const times = new Map<string, number[]>(scenarios.map(([name]) => [name, []]));
  try {
    const login = await fetch(`${base}/api/auth/login`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: BENCH_USER, password: process.env.DEMO_USER_PASSWORD ?? "" }),
    });
    if (login.status !== 200) throw new Error(`login as ${BENCH_USER} failed (HTTP ${login.status}); re-run the seed script`);
    const cookie = login.headers.getSetCookie()[0]!.split(";")[0]!;
    for (let round = 0; round < WARMUP_ROUNDS + ROUNDS; round++) {
      for (const [name, path, body] of scenarios) {
        const t0 = performance.now();
        const res = await fetch(base + path, body === undefined ? { headers: { Cookie: cookie } } : {
          method: "POST", headers: { Cookie: cookie, "Content-Type": "application/json" }, body: JSON.stringify(body),
        });
        await res.arrayBuffer();
        const ms = performance.now() - t0;
        if (res.status !== 200) throw new Error(`${name}: HTTP ${res.status}`);
        if (round >= WARMUP_ROUNDS) times.get(name)!.push(ms);
      }
    }
    // EXPLAIN exactly what the API runs (page statement) for a typical keyword search.
    const { page } = buildSearchQueries(viewerFor("BUSINESS_USER"), { q: "refund", page: 1, pageSize: 20 });
    const { rows } = await pool.query(`EXPLAIN (ANALYZE, FORMAT JSON) ${page.text}`, page.values);
    const plan = (rows[0] as { "QUERY PLAN": Array<{ Plan: PlanNode; "Execution Time": number }> })["QUERY PLAN"][0]!;
    return { times, explain: { executionMs: plan["Execution Time"], scans: scanNodes(plan.Plan) } };
  } finally {
    server.close();
    await pool.end();
  }
}

interface PlanNode { "Node Type": string; "Index Name"?: string; Plans?: PlanNode[] }
function scanNodes(node: PlanNode): string[] {
  const own = /Scan/.test(node["Node Type"]) ? [`${node["Node Type"]}${node["Index Name"] ? ` (${node["Index Name"]})` : ""}`] : [];
  return [...own, ...(node.Plans ?? []).flatMap(scanNodes)];
}

async function main() {
  const probe = createPool(config.db);
  const objects = (await probe.query<{ n: number }>("SELECT count(*)::int AS n FROM catalog_search")).rows[0]!.n;
  const someTable = (await probe.query<{ f: string }>(
    "SELECT full_name AS f FROM catalog_search WHERE object_type = 'TABLE' ORDER BY full_name LIMIT 1")).rows[0]!.f;
  await probe.end();

  const scenarios: Scenario[] = [
    ["browse, first page", "/api/search"],
    ["keyword in definitions (common)", "/api/search?q=transaction"],
    ["name fragment", "/api/search?q=refu"],
    ["specific name", "/api/search?q=refund_amount"],
    ["no match", "/api/search?q=zzqxv"],
    ["filters only", "/api/search?type=COLUMN&domain=Finance&sensitivity=CONFIDENTIAL"],
    ["keyword + status filter", "/api/search?q=invoice&status=DRIFTED"],
    ["deep page (page 200 x 50)", "/api/search?page=200&pageSize=50"],
    ["table detail (24 columns)", `/api/tables/${someTable}`],
    ["recently viewed (own events)", "/api/activity/recent"],
    ["popular datasets (30 days)", "/api/activity/popular"],
    ["popular datasets (365 days)", "/api/activity/popular?days=365"],
    ["assistant: column question", "/api/assistant/ask", { question: "What is the refund amount in local currency?" }],
    ["assistant: table question", "/api/assistant/ask", { question: "Which table holds customer invoices?" }],
    ["assistant: nothing similar", "/api/assistant/ask", { question: "zzqxv quokka telemetry" }],
  ];

  console.log(`# Search benchmark\n\nDatabase: ${benchDb} (${objects} objects), assistant embeddings ${embedder.model}, ` +
              `${ROUNDS} measured rounds x ` +
              `${scenarios.length} scenarios per mode, sequential, after ${WARMUP_ROUNDS} warm-up rounds.\n`);
  for (const mode of MODES) {
    const { times, explain } = await runMode(mode, scenarios);
    console.log(`## ${mode.name}\n\n| Scenario | p50 ms | p95 ms | max ms |\n|---|---:|---:|---:|`);
    const all: number[] = [];
    for (const [name] of scenarios) {
      const t = times.get(name)!.sort((a, b) => a - b);
      all.push(...t);
      console.log(`| ${name} | ${percentile(t, 50).toFixed(1)} | ${percentile(t, 95).toFixed(1)} | ${t.at(-1)!.toFixed(1)} |`);
    }
    all.sort((a, b) => a - b);
    console.log(`| **all requests (${all.length})** | **${percentile(all, 50).toFixed(1)}** | ` +
                `**${percentile(all, 95).toFixed(1)}** | **${all.at(-1)!.toFixed(1)}** |\n`);
    console.log(`EXPLAIN ANALYZE \`q=refund\`: execution ${explain.executionMs.toFixed(1)} ms; scans: ` +
                `${explain.scans.join(", ")}\n`);
  }
}

main().catch((e: unknown) => {
  console.error(e instanceof Error ? e.message : e);
  process.exit(1);
});
