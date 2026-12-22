import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import type { AssistantBehaviour, AssistantCitation } from "../api/types";
import { ErrorMessage } from "../components/Feedback";

const BEHAVIOUR: Record<AssistantBehaviour, { label: string; className: string }> = {
  ANSWER: { label: "Answer", className: "bg-emerald-100 text-emerald-800 ring-emerald-200" },
  CLARIFY: { label: "Needs clarification", className: "bg-amber-100 text-amber-800 ring-amber-200" },
  NO_ANSWER: { label: "Not found", className: "bg-slate-100 text-slate-700 ring-slate-300" },
};

const EXAMPLES = [
  "What is the business definition of order_amount?",
  "Where is the refund reason stored?",
  "Which table contains customer addresses?",
];

export function citationLink(c: AssistantCitation): string {
  return c.objectType === "TABLE" ? `/tables/${c.tableFullName}`
    : `/tables/${c.tableFullName}#col-${c.fullName.slice(c.tableFullName.length + 1)}`;
}

/** Ask a question about the catalog metadata; answers cite only objects the signed-in user may see (ADR-033). */
export function AssistantPage() {
  const [question, setQuestion] = useState("");
  const ask = useMutation({ mutationFn: api.ask });
  const trimmed = question.trim();
  const submit = (q: string) => {
    if (q.trim().length >= 3) ask.mutate(q.trim());
  };

  return (
    <div className="max-w-3xl space-y-5">
      <div>
        <h1 className="text-xl font-semibold">Metadata assistant</h1>
        <p className="mt-1 text-sm text-slate-600">
          Ask where data lives or what a field means. Answers are built only from approved catalog metadata you are
          allowed to see. The assistant cannot query data or change metadata.
        </p>
      </div>

      <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); submit(question); }}>
        <label htmlFor="question" className="block text-sm font-medium text-slate-700">Question</label>
        <div className="flex gap-2">
          <input id="question" value={question} maxLength={500} onChange={(e) => setQuestion(e.target.value)}
                 placeholder="e.g. Where is the refund reason stored?"
                 className="flex-1 rounded-md border border-slate-300 px-3 py-2 text-sm" />
          <button type="submit" disabled={trimmed.length < 3 || ask.isPending}
                  className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50">
            {ask.isPending ? "Searching…" : "Ask"}
          </button>
        </div>
        <div className="flex flex-wrap gap-2 text-xs">
          <span className="text-slate-500">Try:</span>
          {EXAMPLES.map((q) => (
            <button key={q} type="button" className="text-indigo-600 hover:underline"
                    onClick={() => { setQuestion(q); submit(q); }}>{q}</button>
          ))}
        </div>
      </form>

      {ask.isError && <ErrorMessage error={ask.error} />}

      {ask.data && (
        <section aria-label="Assistant answer" className="space-y-3 rounded-lg border border-slate-200 bg-white p-4">
          <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${BEHAVIOUR[ask.data.behaviour].className}`}>
            {BEHAVIOUR[ask.data.behaviour].label}
          </span>
          <p className="whitespace-pre-line text-sm text-slate-800">{ask.data.answer}</p>
          {ask.data.citations.length > 0 && (
            <div>
              <h2 className="text-sm font-medium text-slate-700">Sources</h2>
              <ol className="mt-1 space-y-1 text-sm">
                {ask.data.citations.map((c) => (
                  <li key={c.ref}>
                    [{c.ref}]{" "}
                    <Link to={citationLink(c)} className="font-medium text-indigo-600 hover:underline">
                      {c.businessName ?? c.fullName}
                    </Link>{" "}
                    <span className="font-mono text-xs text-slate-500">{c.fullName}</span>
                  </li>
                ))}
              </ol>
            </div>
          )}
          <p className="border-t border-slate-100 pt-2 text-xs text-slate-500">
            {ask.data.embeddingModel.startsWith("mock")
              ? <><strong>Simulated</strong>: lexical mock embeddings ({ask.data.embeddingModel})</>
              : <>Search: {ask.data.embeddingLabel.toLowerCase()} ({ask.data.embeddingModel}), running locally</>}
            {" "}and an extractive answerer ({ask.data.answerer}, <strong>simulated</strong>) that quotes approved
            definitions; no language model writes the answer.
          </p>
        </section>
      )}
    </div>
  );
}
