/**
 * POST /api/assistant/ask (Phase 8a, ADR-033): answer a question from catalog metadata the caller may read.
 *
 * The viewer comes from the session; retrieval filters by permission in SQL; the [Simulated] mock answerer uses only
 * what was retrieved. The question text is not stored (NFR9): the audit row records the behaviour and the number of
 * citations only. The assistant cannot run SQL or change metadata -- it has no code path for either.
 */
import { Router } from "express";
import { z } from "zod";
import { currentUser, currentViewer, requireJson, requireUser } from "../auth/middleware.js";
import { audit } from "../auth/service.js";
import type { Database } from "../db.js";
import { answerFrom } from "./answerer.js";
import type { Embedder } from "./embedder.js";
import { retrieve } from "./retrieval.js";

const askBody = z.object({ question: z.string().trim().min(3).max(500) }).strict();

export function assistantRouter(db: Database, embedder: Embedder): Router {
  const r = Router();
  r.post("/assistant/ask", requireUser, requireJson, async (req, res) => {
    const { question } = askBody.parse(req.body);
    const user = currentUser(res);
    const result = answerFrom(await retrieve(db, embedder, currentViewer(res), question), embedder.answerParams);
    await audit(db, "ASSISTANT_ASKED", user.userId, { type: "ASSISTANT" },
                { behaviour: result.behaviour, citations: result.citations.length });
    res.json({ ...result, embeddingModel: embedder.model, embeddingLabel: embedder.label, answerer: "mock-extractive" });
  });
  return r;
}
