/**
 * POST /api/assistant/ask (Phase 8a, ADR-033): answer a question from catalog metadata the caller may read.
 *
 * The viewer comes from the session; retrieval filters by permission in SQL; the [Simulated] mock answerer uses only
 * what was retrieved. The question text is not stored (NFR9): the audit row records the behaviour and the number of
 * citations only. The assistant cannot run SQL or change metadata -- it has no code path for either.
 *
 * POST /api/assistant/summarize (Phase 8c, ADR-038): on request, the optional local LLM rewrites an ANSWER as prose.
 * The client sends the question again (nothing is stored between the two calls); retrieval and the permission filter
 * run again from the session, and the LLM sees only those chunks. Its output is validated; on any failure the response
 * carries the extractive answer and the reason (fail closed).
 */
import { Router } from "express";
import { z } from "zod";
import { currentUser, currentViewer, requireJson, requireUser } from "../auth/middleware.js";
import { audit } from "../auth/service.js";
import type { Database } from "../db.js";
import { answerFrom } from "./answerer.js";
import type { Embedder } from "./embedder.js";
import { generateAnswer, type Llm } from "./llm.js";
import { retrieve } from "./retrieval.js";

const askBody = z.object({ question: z.string().trim().min(3).max(500) }).strict();

export interface LlmOptions { llm: Llm; timeoutMs: number }

export function assistantRouter(db: Database, embedder: Embedder, llm?: LlmOptions): Router {
  const r = Router();
  r.post("/assistant/ask", requireUser, requireJson, async (req, res) => {
    const { question } = askBody.parse(req.body);
    const user = currentUser(res);
    const result = answerFrom(await retrieve(db, embedder, currentViewer(res), question), embedder.answerParams);
    await audit(db, "ASSISTANT_ASKED", user.userId, { type: "ASSISTANT" },
                { behaviour: result.behaviour, citations: result.citations.length });
    res.json({ ...result, embeddingModel: embedder.model, embeddingLabel: embedder.label, answerer: "mock-extractive",
               llmModel: llm?.llm.model ?? null });
  });

  r.post("/assistant/summarize", requireUser, requireJson, async (req, res) => {
    const { question } = askBody.parse(req.body);
    if (!llm) {
      res.status(503).json({ error: { code: "LLM_NOT_CONFIGURED", message: "no local LLM is configured (LLM_PROVIDER=mock)" } });
      return;
    }
    const user = currentUser(res);
    const chunks = await retrieve(db, embedder, currentViewer(res), question);
    const result = answerFrom(chunks, embedder.answerParams);
    const generation = result.behaviour === "ANSWER"
      ? await generateAnswer(llm.llm, question, chunks, result.citations, llm.timeoutMs)
      : null;                                           // CLARIFY / NO_ANSWER never reach the model
    await audit(db, "ASSISTANT_SUMMARIZED", user.userId, { type: "ASSISTANT" }, {
      behaviour: result.behaviour, citations: result.citations.length, model: llm.llm.model,
      status: generation?.status ?? "SKIPPED", ms: generation?.ms ?? 0,
    });
    res.json({ ...result, embeddingModel: embedder.model, embeddingLabel: embedder.label, answerer: "mock-extractive",
               llmModel: llm.llm.model, generation });
  });
  return r;
}
