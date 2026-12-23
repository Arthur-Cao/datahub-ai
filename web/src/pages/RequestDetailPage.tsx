import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { ApiError, api } from "../api/client";
import type { ChangeRequest, GovernedValues, PublishJobStatus } from "../api/types";
import { RequestStatusBadge } from "../components/Badges";
import { ErrorMessage, Loading, RestrictedNote } from "../components/Feedback";
import { NOTIFICATIONS_KEY } from "../components/Notifications";
import { formatDateTime } from "../hooks";

const FIELDS: Array<{ key: keyof GovernedValues; label: string; tableOnly?: boolean }> = [
  { key: "businessName", label: "Business name" },
  { key: "businessDefinition", label: "Definition" },
  { key: "dataDomain", label: "Domain", tableOnly: true },
  { key: "dataOwner", label: "Owner", tableOnly: true },
  { key: "sensitivity", label: "Sensitivity" },
];

export function RequestDetailPage() {
  const id = Number(useParams().id);
  const query = useQuery({ queryKey: ["request", id], queryFn: () => api.request(id), retry: false });
  if (query.isPending) return <Loading />;
  if (query.isError) {
    if (query.error instanceof ApiError && query.error.status === 404) {
      return <div className="space-y-2"><h1 className="text-xl font-semibold">Request not found</h1>
        <Link to="/requests" className="text-sm font-medium text-indigo-600 hover:underline">Back to requests</Link></div>;
    }
    return <ErrorMessage error={query.error} />;
  }
  return <RequestView r={query.data} />;
}

const PUBLISH_TEXT: Record<PublishJobStatus, string> = {
  PENDING: "Queued: the approved definition will be written to Unity Catalog by the next publishing run.",
  PUBLISHED: "Published: the Unity Catalog comment now equals the approved definition.",
  SKIPPED_UNCHANGED: "Published: Unity Catalog already had this text, nothing needed to change.",
  SUPERSEDED: "Superseded: a later approved change to this object replaced this one before it was published.",
  FAILED: "Publishing failed. A Data Governance Officer or Administrator can retry it on the Publishing page.",
};

function PublishPanel({ job }: { job: NonNullable<ChangeRequest["publishJob"]> }) {
  const tone = job.status === "FAILED" ? "border-red-200 bg-red-50 text-red-900"
    : job.status === "PENDING" ? "border-indigo-200 bg-indigo-50 text-indigo-900" : "border-slate-200 bg-white text-slate-700";
  return (
    <section className={`rounded-lg border p-3 text-sm ${tone}`} aria-label="Publishing">
      <p><span className="font-medium">Publish job #{job.jobId}</span> (definition v{job.definitionVersion}) — {PUBLISH_TEXT[job.status]}</p>
      {job.status === "PENDING" && job.attempts > 0 && <p className="mt-1">Retrying after {job.attempts} failed attempt(s).</p>}
      {job.lastError && <p className="mt-1 font-mono text-xs">{job.lastError}</p>}
      <p className="mt-1 text-xs opacity-75">Publishing targets the <strong>simulated</strong> Unity Catalog.</p>
    </section>
  );
}

function RequestView({ r }: { r: ChangeRequest }) {
  const queryClient = useQueryClient();
  const [comment, setComment] = useState("");
  const action = useMutation({
    mutationFn: (a: "submit" | "withdraw" | "approve" | "reject") =>
      api.requestAction(r.requestId, a, { version: r.version, ...(comment.trim() ? { comment: comment.trim() } : {}) }),
    onSuccess: (updated) => {
      setComment("");
      queryClient.setQueryData(["request", r.requestId], updated);
      void queryClient.invalidateQueries({ queryKey: ["requests"] });
      void queryClient.invalidateQueries({ queryKey: NOTIFICATIONS_KEY });
      if (updated.status === "APPROVED") {
        void queryClient.invalidateQueries({ queryKey: ["table"] });
        void queryClient.invalidateQueries({ queryKey: ["search"] });
        void queryClient.invalidateQueries({ queryKey: ["overview"] });
      }
    },
    onError: (e) => {
      // Someone else changed the request meanwhile: show the message and the latest state.
      if (e instanceof ApiError && e.status === 409) void queryClient.invalidateQueries({ queryKey: ["request", r.requestId] });
    },
  });
  const can = (a: string) => r.allowedActions.includes(a as never);
  const tableName = r.fullName.split(".").slice(0, 3).join(".");
  const objectLink = r.objectType === "TABLE" ? `/tables/${tableName}` : `/tables/${tableName}#col-${r.fullName.split(".")[3]}`;
  const button = "rounded-md px-4 py-2 text-sm font-medium disabled:opacity-50";

  return (
    <div className="max-w-4xl space-y-6">
      <nav className="text-sm text-slate-500"><Link to="/requests" className="hover:underline">Requests</Link> / #{r.requestId}</nav>
      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-tight">Change request #{r.requestId}</h1>
          <RequestStatusBadge status={r.status} />
        </div>
        <p className="text-sm text-slate-600">
          {r.objectType === "TABLE" ? "Table" : "Column"} <Link to={objectLink} className="font-mono text-indigo-700 hover:underline">{r.fullName}</Link>
          {" · "}requested by <strong>{r.requester}</strong>
          {r.reviewer && <> · reviewed by <strong>{r.reviewer}</strong></>}
          {r.externalRef && <> · from sample data {r.externalRef}</>}
        </p>
      </header>

      <section className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
            <tr><th className="px-3 py-2">Field</th><th className="px-3 py-2">Current (v{r.baseVersion ?? "—"})</th><th className="px-3 py-2">Proposed</th></tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {FIELDS.filter((f) => !f.tableOnly || r.objectType === "TABLE").map((f) => {
              const before = r.currentValues?.[f.key] ?? null;
              const after = r.proposedValues[f.key] ?? null;
              const hidden = f.key === "businessDefinition" && r.definitionRestricted;
              const changed = !hidden && before !== after;
              return (
                <tr key={f.key} className={`align-top ${changed ? "bg-amber-50" : ""}`} data-changed={changed || undefined}>
                  <th className="px-3 py-2 text-left font-medium text-slate-600">{f.label}{changed && <span className="ml-1 text-amber-700">•</span>}</th>
                  <td className="px-3 py-2 text-slate-600">{hidden ? <RestrictedNote /> : (before ?? <em className="text-slate-400">none</em>)}</td>
                  <td className="px-3 py-2 text-slate-900">{hidden ? <RestrictedNote /> : after}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>

      {r.justification && <p className="text-sm text-slate-700"><span className="font-medium">Justification:</span> {r.justification}</p>}
      {r.reviewComment && <p className="text-sm text-slate-700"><span className="font-medium">Review comment:</span> {r.reviewComment}</p>}

      {r.allowedActions.length > 0 && (
        <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          {(can("approve") || can("reject")) && (
            <label className="block text-sm font-medium text-slate-700">Review comment {can("reject") && "(required to reject)"}
              <textarea value={comment} onChange={(e) => setComment(e.target.value)} maxLength={2000}
                        className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm" />
            </label>
          )}
          <div className="flex flex-wrap gap-3">
            {can("approve") && <button type="button" disabled={action.isPending} onClick={() => action.mutate("approve")}
                                       className={`${button} bg-emerald-700 text-white hover:bg-emerald-600`}>Approve</button>}
            {can("reject") && <button type="button" disabled={action.isPending || !comment.trim()} onClick={() => action.mutate("reject")}
                                      className={`${button} bg-rose-700 text-white hover:bg-rose-600`}>Reject</button>}
            {can("edit") && <Link to={`/requests/${r.requestId}/edit`} className={`${button} border border-slate-300 text-slate-700 hover:bg-slate-100`}>Edit</Link>}
            {can("submit") && <button type="button" disabled={action.isPending} onClick={() => action.mutate("submit")}
                                      className={`${button} bg-slate-900 text-white hover:bg-slate-700`}>Submit for approval</button>}
            {can("withdraw") && <button type="button" disabled={action.isPending} onClick={() => action.mutate("withdraw")}
                                        className={`${button} border border-slate-300 text-slate-700 hover:bg-slate-100`}>Withdraw</button>}
          </div>
          {action.isError && <ErrorMessage error={action.error} />}
        </section>
      )}
      {r.status === "PENDING_APPROVAL" && r.allowedActions.includes("withdraw") && (
        <p className="text-xs text-slate-500">A Data Governance Officer other than you will review this request.</p>
      )}
      {r.publishJob && <PublishPanel job={r.publishJob} />}

      <section className="space-y-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500">History</h2>
        <ol className="space-y-1 text-sm">
          {r.history.map((h, i) => (
            <li key={i} className="text-slate-700">
              <span className="text-slate-500">{formatDateTime(h.occurredAt)}</span> · {h.fromStatus ? `${h.fromStatus} → ` : "created as "}
              <strong>{h.toStatus}</strong>{h.actor ? <> by {h.actor}</> : h.fromStatus && <> by the publishing job</>}
              {h.comment && <> — “{h.comment}”</>}
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
