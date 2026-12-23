import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router";
import { api } from "../api/client";
import { REQUEST_STATUSES, type RequestScope, type RequestStatus } from "../api/types";
import { useCan } from "../auth";
import { RequestStatusBadge } from "../components/Badges";
import { ErrorMessage, Loading } from "../components/Feedback";
import { useQueues } from "../components/Notifications";
import { Pagination } from "../components/Pagination";
import { formatDateTime } from "../hooks";

type Scope = RequestScope;

export function RequestsPage() {
  const [params, setParams] = useSearchParams();
  const canReview = useCan("change-request:review");
  const canAudit = useCan("audit:read");
  const canReadAll = canReview || canAudit;
  const requested = params.get("scope") as Scope | null;
  const scope: Scope = requested === "hod" ? "hod" : requested === "review" && canReview ? "review"
    : requested === "all" && canReadAll ? "all" : "mine";
  // "My approvals" (head of department, ADR-040) appears when something waits for this user, or when it is open.
  const hodPending = useQueues().hod?.pending ?? 0;
  const showHodTab = hodPending > 0 || scope === "hod";
  const statusParam = params.get("status");
  const status = REQUEST_STATUSES.includes(statusParam as RequestStatus) ? (statusParam as RequestStatus) : undefined;
  const page = Math.max(1, Number(params.get("page")) || 1);

  const query = useQuery({ queryKey: ["requests", scope, status, page], queryFn: () => api.requests({ scope, status, page }),
                           placeholderData: keepPreviousData });
  const update = (next: Record<string, string | undefined>) => {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) (v ? p.set(k, v) : p.delete(k));
    if (!("page" in next)) p.delete("page");
    setParams(p);
  };
  const tab = (s: Scope, label: string) => (
    <button type="button" onClick={() => update({ scope: s === "mine" ? undefined : s, status: undefined })}
            className={`rounded-full px-4 py-1.5 text-sm font-semibold ${scope === s ? "bg-brand-700 text-white" : "text-slate-700 hover:bg-brand-50"}`}>
      {label}
    </button>
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold tracking-tight">Change requests</h1>
        <div className="flex gap-1" role="tablist">
          {tab("mine", "My requests")}
          {showHodTab && tab("hod", "My approvals")}
          {canReview && tab("review", "Review queue")}
          {canReadAll && tab("all", "All")}
        </div>
      </div>
      <label className="flex items-center gap-2 text-sm text-slate-700">Status
        <select value={status ?? ""} onChange={(e) => update({ status: e.target.value || undefined })}
                className="rounded-md border border-slate-300 px-2 py-1 text-sm">
          <option value="">{scope === "review" ? "Pending governance approval" : scope === "hod" ? "Pending HOD approval" : "Any"}</option>
          {REQUEST_STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
      </label>

      {query.isPending ? <Loading /> : query.isError ? <ErrorMessage error={query.error} /> : query.data.items.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">
          {scope === "review" ? "Nothing is waiting for review." : scope === "hod" ? "Nothing is waiting for your approval."
            : "No requests yet. Propose a change from any table or column page."}
        </p>
      ) : (
        <>
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
            <table className="min-w-full divide-y divide-slate-200 text-sm">
              <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
                <tr><th className="px-3 py-2">#</th><th className="px-3 py-2">Object</th><th className="px-3 py-2">Status</th>
                  <th className="px-3 py-2">Requester</th><th className="px-3 py-2">Submitted</th><th className="px-3 py-2">Head of department</th>
                  <th className="px-3 py-2">Reviewer</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {query.data.items.map((r) => (
                  <tr key={r.requestId}>
                    <td className="px-3 py-2"><Link to={`/requests/${r.requestId}`} className="font-medium text-brand-700 hover:underline">#{r.requestId}</Link></td>
                    <td className="px-3 py-2"><span className="text-xs text-slate-500">{r.objectType}</span> <span className="font-mono text-xs">{r.fullName}</span></td>
                    <td className="px-3 py-2"><RequestStatusBadge status={r.status} /></td>
                    <td className="px-3 py-2">{r.requester}</td>
                    <td className="px-3 py-2 text-slate-600">{formatDateTime(r.submittedAt)}</td>
                    <td className="px-3 py-2 text-slate-600">{r.hod ?? "—"}</td>
                    <td className="px-3 py-2 text-slate-600">{r.reviewer ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination page={page} pageSize={query.data.pageSize} total={query.data.total} totalCapped={false}
                      onPageChange={(p) => update({ page: String(p) })} />
        </>
      )}
    </div>
  );
}
