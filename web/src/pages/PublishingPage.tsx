import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router";
import { api } from "../api/client";
import { PUBLISH_JOB_STATUSES, type PublishJob, type PublishJobStatus } from "../api/types";
import { useCan } from "../auth";
import { ErrorMessage, Loading } from "../components/Feedback";
import { Pagination } from "../components/Pagination";
import { formatDateTime } from "../hooks";

const JOB_STATUS: Record<PublishJobStatus, { label: string; className: string }> = {
  PENDING: { label: "Pending", className: "bg-brand-100 text-brand-800 ring-brand-200" },
  PUBLISHED: { label: "Published", className: "bg-emerald-100 text-emerald-800 ring-emerald-200" },
  SKIPPED_UNCHANGED: { label: "Already in sync", className: "bg-slate-100 text-slate-700 ring-slate-300" },
  SUPERSEDED: { label: "Superseded", className: "bg-slate-200 text-slate-600 ring-slate-300" },
  FAILED: { label: "Failed", className: "bg-red-100 text-red-800 ring-red-200" },
};

function JobStatusBadge({ status }: { status: PublishJobStatus }) {
  const s = JOB_STATUS[status];
  return <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset whitespace-nowrap ${s.className}`}>{s.label}</span>;
}

function objectLink(j: PublishJob): string {
  const parts = j.fullName.split(".");
  const table = parts.slice(0, 3).join(".");
  return j.objectType === "TABLE" ? `/tables/${table}` : `/tables/${table}#col-${parts[3]}`;
}

/** Publish jobs: approved definitions on their way to the (simulated) Unity Catalog. DGO and Administrator only. */
export function PublishingPage() {
  const canRead = useCan("audit:read");
  const canRetry = useCan("publish:retry");
  const [params, setParams] = useSearchParams();
  const statusParam = params.get("status");
  const status = PUBLISH_JOB_STATUSES.includes(statusParam as PublishJobStatus) ? (statusParam as PublishJobStatus) : undefined;
  const page = Math.max(1, Number(params.get("page")) || 1);
  const queryClient = useQueryClient();

  const query = useQuery({ queryKey: ["publish-jobs", status, page], queryFn: () => api.publishJobs({ status, page }),
                           placeholderData: keepPreviousData, enabled: canRead });
  const retry = useMutation({
    mutationFn: (id: number) => api.retryPublishJob(id),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["publish-jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["request"] });
    },
  });

  if (!canRead) {
    return <p className="text-sm text-slate-600">Only Data Governance Officers and Administrators can see the publishing queue.</p>;
  }
  const update = (next: Record<string, string | undefined>) => {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) (v ? p.set(k, v) : p.delete(k));
    if (!("page" in next)) p.delete("page");
    setParams(p);
  };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Publishing</h1>
        <p className="text-sm text-slate-600">
          Approved definitions are written to the <strong>simulated</strong> Unity Catalog by the batch job
          <code className="mx-1 rounded bg-slate-100 px-1 text-xs">python -m datahub_ai publish-approved</code>.
        </p>
      </div>

      {query.data && (
        <div className="flex flex-wrap gap-2" role="group" aria-label="Filter by status">
          <button type="button" onClick={() => update({ status: undefined })}
                  className={`rounded-full px-4 py-1.5 text-sm font-semibold ${!status ? "bg-brand-700 text-white" : "text-slate-700 hover:bg-brand-50"}`}>
            All
          </button>
          {PUBLISH_JOB_STATUSES.map((s) => (
            <button key={s} type="button" onClick={() => update({ status: s })}
                    className={`rounded-full px-4 py-1.5 text-sm font-semibold ${status === s ? "bg-brand-700 text-white" : "text-slate-700 hover:bg-brand-50"}`}>
              {JOB_STATUS[s].label} ({query.data.counts[s] ?? 0})
            </button>
          ))}
        </div>
      )}
      {retry.isError && <ErrorMessage error={retry.error} />}

      {query.isPending ? <Loading /> : query.isError ? <ErrorMessage error={query.error} /> : query.data.items.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">No publish jobs.</p>
      ) : (
        <>
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
            <table className="min-w-full divide-y divide-slate-200 text-sm">
              <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
                <tr><th className="px-3 py-2">Job</th><th className="px-3 py-2">Object</th><th className="px-3 py-2">Version</th>
                  <th className="px-3 py-2">Status</th><th className="px-3 py-2">Attempts</th><th className="px-3 py-2">Request</th>
                  <th className="px-3 py-2">Created</th><th className="px-3 py-2">Finished</th><th className="px-3 py-2"></th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {query.data.items.map((j) => (
                  <tr key={j.jobId} className="align-top">
                    <td className="px-3 py-2">#{j.jobId}</td>
                    <td className="px-3 py-2">
                      <span className="text-xs text-slate-500">{j.objectType}</span>{" "}
                      <Link to={objectLink(j)} className="font-mono text-xs text-brand-700 hover:underline">{j.fullName}</Link>
                      {j.lastError && <div className="mt-1 font-mono text-xs text-red-700">{j.lastError}</div>}
                    </td>
                    <td className="px-3 py-2">v{j.definitionVersion}</td>
                    <td className="px-3 py-2"><JobStatusBadge status={j.status} /></td>
                    <td className="px-3 py-2">{j.attempts}</td>
                    <td className="px-3 py-2">{j.requestId
                      ? <Link to={`/requests/${j.requestId}`} className="text-brand-700 hover:underline">#{j.requestId}</Link>
                      : <span className="text-xs text-slate-500">bulk (CLI)</span>}</td>
                    <td className="px-3 py-2 text-slate-600">{formatDateTime(j.createdAt)}</td>
                    <td className="px-3 py-2 text-slate-600">{formatDateTime(j.finishedAt)}</td>
                    <td className="px-3 py-2">
                      {j.status === "FAILED" && canRetry && (
                        <button type="button" disabled={retry.isPending} onClick={() => retry.mutate(j.jobId)}
                                aria-label={`Retry job ${j.jobId}`}
                                className="rounded-md border border-slate-300 px-3 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50">
                          Retry
                        </button>
                      )}
                    </td>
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
