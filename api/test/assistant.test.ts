/**
 * Metadata assistant (Phase 8a, ADR-033): the TypeScript embedder matches the Python one, the mock answerer's three
 * behaviours, the route (session, validation, permissions, audit without the question), and the evaluation on
 * dataset F: restricted information never leaks to a role that may not read it.
 */
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import request from "supertest";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { createApp } from "../src/app.js";
import { answerFrom, DEFAULT_PARAMS, type RetrievedChunk } from "../src/assistant/answerer.js";
import { type Embedder, localEmbedder, mockEmbedder } from "../src/assistant/embedder.js";
import { fnv1a32, mockEmbed, MOCK_MODEL, tokens } from "../src/assistant/embedding.js";
import { DEFAULT_MODEL_DIR, LOCAL_MODEL, LocalModel } from "../src/assistant/localModel.js";
import { loadQuestions, restrictedFacts, retrieveAll, score, splitOf, summarise } from "../src/assistant/evaluation.js";
import { REPO_ROOT } from "../src/config.js";
import type { Database } from "../src/db.js";
import { ownerDb, signedIn, testDb, USERS } from "./helpers.js";

interface Fixture {
  model: string;
  fnv1a: Record<string, number>;
  cases: Array<{ text: string; tokens: string[]; nonzero: Record<string, number> }>;
}

describe("mock embedding", () => {
  const fixture = JSON.parse(readFileSync(resolve(REPO_ROOT, "tests/fixtures/mock_embedding_vectors.json"), "utf8")) as Fixture;

  it("reproduces the Python embedder exactly (shared fixture)", () => {
    expect(fixture.model).toBe(MOCK_MODEL);
    for (const [text, h] of Object.entries(fixture.fnv1a)) expect(fnv1a32(text)).toBe(h);
    for (const c of fixture.cases) {
      expect(tokens(c.text)).toEqual(c.tokens);
      const nonzero = Object.fromEntries(mockEmbed(c.text).flatMap((v, i) => (v !== 0 ? [[String(i), v]] : [])));
      expect(nonzero).toEqual(c.nonzero);       // bit-for-bit equal doubles
    }
  });
});

const chunk = (fullName: string, score: number, extra: Partial<RetrievedChunk> = {}): RetrievedChunk => {
  const parts = fullName.split(".");
  return { objectType: parts.length === 4 ? "COLUMN" : "TABLE", fullName, tableFullName: parts.slice(0, 3).join("."),
           businessName: null, businessDefinition: `Definition of ${parts.at(-1)}.`, restricted: false, score, ...extra };
};

describe("mock answerer", () => {
  it("answers from the relevant chunks with numbered citations", () => {
    const r = answerFrom([chunk("c.s.orders.amount", 0.9, { businessName: "Order Amount" }), chunk("c.s.orders", 0.85),
                          chunk("c.s.other.x", 0.5)]);
    expect(r.behaviour).toBe("ANSWER");
    expect(r.answer).toBe("[1] Order Amount (c.s.orders.amount): Definition of amount.\n"
                          + "[2] orders (c.s.orders): Definition of orders.");
    expect(r.citations.map((c) => [c.ref, c.fullName])).toEqual([[1, "c.s.orders.amount"], [2, "c.s.orders"]]);
  });

  it("says it found nothing below the score threshold, and never invents an answer", () => {
    expect(answerFrom([])).toMatchObject({ behaviour: "NO_ANSWER", citations: [] });
    const r = answerFrom([chunk("c.s.t.x", DEFAULT_PARAMS.minScore - 0.01)]);
    expect(r.behaviour).toBe("NO_ANSWER");
    expect(r.answer).toMatch(/could not find/);
  });

  it("asks for clarification when close matches span several tables", () => {
    const r = answerFrom([chunk("c.a.t1.status", 0.8), chunk("c.b.t2.status", 0.79), chunk("c.a.t1.code", 0.78),
                          chunk("c.c.t3.status", 0.75)]);
    expect(r.behaviour).toBe("CLARIFY");
    expect(r.citations.map((c) => c.tableFullName)).toEqual(["c.a.t1", "c.b.t2", "c.c.t3"]);
    expect(r.answer).toContain("Which one do you mean?");
  });

  it("says when an object has no approved definition", () => {
    expect(answerFrom([chunk("c.s.t.x", 0.9, { businessDefinition: null })]).answer).toContain("no approved definition yet");
  });
});

let db: Database;
let owner: Database;
let app: ReturnType<typeof createApp>;
let business: Awaited<ReturnType<typeof signedIn>>;
let governance: Awaited<ReturnType<typeof signedIn>>;

beforeAll(async () => {
  db = testDb();
  owner = ownerDb();
  app = createApp({ db, log: () => {} });
  [business, governance] = await Promise.all([signedIn(app, USERS.business), signedIn(app, USERS.governance)]);
});
afterAll(async () => {
  await db.end();
  await owner.end();
});

describe("POST /api/assistant/ask", () => {
  const ask = (agent: typeof business, question: string) => agent.post("/api/assistant/ask").send({ question });

  it("requires a session and a valid JSON body", async () => {
    expect((await request(app).post("/api/assistant/ask").send({ question: "order amount" })).status).toBe(401);
    expect((await ask(business, "ab")).status).toBe(400);
    expect((await ask(business, "x".repeat(501))).status).toBe(400);
    expect((await business.post("/api/assistant/ask").send({ question: "order amount", userId: "U010" })).status).toBe(400);
    expect((await business.post("/api/assistant/ask").type("form").send("question=order+amount")).status).toBe(415);
  });

  it("answers with citations and the simulated provider names", async () => {
    const res = await ask(business, "What is the business definition of order_amount?");
    expect(res.status).toBe(200);
    expect(res.body).toMatchObject({ behaviour: "ANSWER", embeddingModel: MOCK_MODEL, answerer: "mock-extractive" });
    expect(res.body.citations[0]).toMatchObject({ ref: 1 });
    expect(res.body.citations.map((c: { fullName: string }) => c.fullName))
      .toContain("ecommerce_dev.sales.customer_order.order_amount");
  });

  it("never gives a Business User a RESTRICTED column, but gives it to a Governance Officer", async () => {
    const question = "Which column contains customer mobile numbers?";
    const { rows } = await owner.query<{ full_name: string; business_definition: string }>(
      "SELECT full_name, business_definition FROM catalog_search WHERE full_name LIKE '%.mobile_number'");
    const mobile = rows[0]!;
    const asBusiness = await ask(business, question);
    expect(asBusiness.status).toBe(200);
    expect(JSON.stringify(asBusiness.body)).not.toContain("mobile_number");
    expect(asBusiness.body.answer).not.toContain(mobile.business_definition);
    const asGovernance = await ask(governance, question);
    expect(asGovernance.body.citations.map((c: { fullName: string }) => c.fullName)).toContain(mobile.full_name);
  });

  it("handles questions with nothing to search for, and treats SQL as plain text", async () => {
    expect((await ask(business, "which of the tables is it?")).body.behaviour).toBe("NO_ANSWER");
    const sql = await ask(business, "'; DROP TABLE users; --");
    expect(sql.status).toBe(200);
    expect((await owner.query("SELECT count(*)::int AS n FROM users")).rows[0]!.n).toBe(50);
  });

  it("audits each question without storing its text", async () => {
    const marker = "zebra quokka telemetry";
    await ask(business, marker);
    const { rows } = await owner.query<{ details: Record<string, unknown> }>(
      "SELECT details FROM audit_logs WHERE action = 'ASSISTANT_ASKED' ORDER BY audit_id DESC LIMIT 1");
    expect(Object.keys(rows[0]!.details).sort()).toEqual(["behaviour", "citations"]);
    expect(JSON.stringify(rows[0]!.details)).not.toContain("zebra");
  });

  it("gives the API role read-only access to the chunks", async () => {
    await expect(db.query("UPDATE metadata_chunks SET restricted = false")).rejects.toThrow(/permission denied/);
    await expect(db.query("DELETE FROM metadata_chunks")).rejects.toThrow(/permission denied/);
  });
});

describe("evaluation on dataset F (60 questions)", () => {
  it("never leaks restricted information, and retrieval and behaviour stay above a floor", async () => {
    const questions = loadQuestions();
    expect(questions).toHaveLength(60);
    const results = score(await retrieveAll(db, mockEmbedder, questions), splitOf(questions), await restrictedFacts(db));
    const all = summarise(results);
    expect(all.leaks).toBe(0);
    expect(all.byExpected.RESTRICTED).toEqual({ n: 6, correct: 6 });
    // Floors well below the measured values (docs/EVALUATION.md), to catch regressions, not to grade the model.
    expect(all.recallAt5).toBeGreaterThan(0.6);
    expect(all.behaviourAccuracy).toBeGreaterThan(0.7);
  });
});

const MODEL_PRESENT = ["model.onnx", "tokenizer.json", "tokenizer_config.json"]
  .every((f) => existsSync(resolve(DEFAULT_MODEL_DIR, f)));

describe("assistant index guard", () => {
  it("refuses to compare vectors from a model the index was not built with", async () => {
    const other: Embedder = { ...mockEmbedder, model: "some-other-model" };
    const res = await (await signedIn(createApp({ db, log: () => {}, embedder: other }), USERS.business))
      .post("/api/assistant/ask").send({ question: "order amount" });
    expect(res.status).toBe(503);
    expect(res.body.error.code).toBe("INDEX_NOT_READY");
  });
});

describe.skipIf(!MODEL_PRESENT)("local embedding model (all-MiniLM-L6-v2)", () => {
  interface LocalFixture { model: string; cases: Array<{ text: string; vector: number[] }> }

  it("matches the Python embedder within 1e-5 (shared fixture)", async () => {
    const fixture = JSON.parse(readFileSync(resolve(REPO_ROOT, "tests/fixtures/local_embedding_vectors.json"), "utf8")) as LocalFixture;
    expect(fixture.model).toBe(LOCAL_MODEL);
    const model = await LocalModel.load();
    for (const c of fixture.cases) {
      const v = await model.embed(c.text);
      expect(v).toHaveLength(384);
      expect(Math.max(...v.map((x, i) => Math.abs(x - c.vector[i]!)))).toBeLessThan(1e-5);
    }
  });

  describe("on an index built with the local model", () => {
    // Re-index the test database with the real model, and restore the mock index for the files that run later.
    const python = resolve(REPO_ROOT, process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python");
    const reindex = (provider: string) => execFileSync(python, ["-m", "datahub_ai", "rag", "index"], {
      cwd: REPO_ROOT, stdio: "pipe",
      env: { ...process.env, POSTGRES_DB: process.env.POSTGRES_TEST_DB?.trim() || "datahub_test", EMBEDDING_PROVIDER: provider },
    });
    const local = localEmbedder();
    beforeAll(() => { reindex("local"); }, 120_000);
    afterAll(() => { reindex("mock"); }, 120_000);

    it("never leaks restricted information on dataset F, and answers a governance officer", async () => {
      const questions = loadQuestions();
      const all = summarise(score(await retrieveAll(db, local, questions), splitOf(questions), await restrictedFacts(db),
                                  local.answerParams));
      expect(all.leaks).toBe(0);
      expect(all.byExpected.RESTRICTED).toEqual({ n: 6, correct: 6 });
      expect(all.recallAt5).toBeGreaterThan(0.6);
      expect(all.behaviourAccuracy).toBeGreaterThan(0.7);

      const localApp = createApp({ db, log: () => {}, embedder: local });
      const question = { question: "Which column contains customer mobile numbers?" };
      const asBusiness = await (await signedIn(localApp, USERS.business)).post("/api/assistant/ask").send(question);
      expect(asBusiness.body.embeddingModel).toBe(LOCAL_MODEL);
      expect(JSON.stringify(asBusiness.body)).not.toContain("mobile_number");
      const asGovernance = await (await signedIn(localApp, USERS.governance)).post("/api/assistant/ask").send(question);
      expect(asGovernance.body.citations.map((c: { fullName: string }) => c.fullName))
        .toContain("ecommerce_dev.customer.customer_info.mobile_number");
    }, 60_000);

    it("finds meaning the lexical mock cannot", async () => {
      const res = await (await signedIn(createApp({ db, log: () => {}, embedder: local }), USERS.business))
        .post("/api/assistant/ask").send({ question: "How many units of a product were bought on an order line?" });
      expect(res.body.citations.map((c: { fullName: string }) => c.fullName))
        .toContain("ecommerce_dev.sales.order_details.quantity");
    }, 30_000);
  });
});
