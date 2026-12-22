import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../api/client";
import { OBJECT_TYPES, SYNC_STATUSES, type ObjectType, type SyncRun } from "../api/types";
import { statusHelp, statusLabel } from "../components/Badges";
import { ErrorMessage, Loading } from "../components/Feedback";
import { formatDateTime } from "../hooks";

const CARD_TONE: Record<string, string> = {
  IN_SYNC: "border-emerald-200", PENDING_PUBLISH: "border-indigo-200", NOT_PUBLISHED: "border-sky-200", DRIFTED: "border-amber-300",
  UNDOCUMENTED: "border-rose-300", ORPHANED: "border-slate-300",
};

export function OverviewPage() {
  const overview = useQuery({ queryKey: ["overview"], queryFn: api.overview });
  const runs = useQuery({ queryKey: ["sync-runs"], queryFn: () => api.syncRuns(10) });

  if (overview.isPending) return <Loading />;
  if (overview.isError) return <ErrorMessage error={overview.error} />;
  const { counts, lastSync, lastSuccessfulSync } = overview.data;
  const lastFailed = lastSync && lastSync.status !== "SUCCEEDED";

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Governance overview</h1>
        <p className="text-sm text-slate-600">
          Approved definitions (DataHub) compared with the comments currently in Unity Catalog.
        </p>
      </div>

      {OBJECT_TYPES.map((type) => <StatusCards key={type} type={type} counts={counts[type]} />)}

      <section className="space-y-3">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500">Synchronisation</h2>
        {lastFailed && (
          <div className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900" role="alert">
            The latest sync run #{lastSync.runId} ended {lastSync.status}
            {lastSync.message ? `: ${lastSync.message}` : ""}. The catalog shows the state of the last successful run.
          </div>
        )}
        <p className="text-sm text-slate-700">
          Last successful sync: {lastSuccessfulSync
            ? `#${lastSuccessfulSync.runId} (${lastSuccessfulSync.mode}) at ${formatDateTime(lastSuccessfulSync.finishedAt)}`
            : "never"}
        </p>
        {runs.data && <SyncRunsTable runs={runs.data.items} />}
      </section>
    </div>
  );
}

function StatusCards({ type, counts }: { type: ObjectType; counts: Record<string, number> }) {
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  return (
    <section className="space-y-3">
      <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500">
        {type === "TABLE" ? "Tables" : "Columns"} ({total.toLocaleString("en-US")})
      </h2>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {SYNC_STATUSES.map((status) => (
          <Link key={status} to={`/?type=${type}&status=${status}`} title={statusHelp(status)}
                className={`rounded-lg border-2 bg-white p-4 shadow-sm transition hover:shadow-md ${CARD_TONE[status]}`}>
            <div className="text-2xl font-semibold">{(counts[status] ?? 0).toLocaleString("en-US")}</div>
            <div className="text-sm text-slate-600">{statusLabel(status)}</div>
          </Link>
        ))}
      </div>
    </section>
  );
}

function SyncRunsTable({ runs }: { runs: SyncRun[] }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
      <table className="min-w-full divide-y divide-slate-200 text-sm">
        <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
          <tr>
            <th className="px-3 py-2">Run</th><th className="px-3 py-2">Mode</th><th className="px-3 py-2">Status</th>
            <th className="px-3 py-2">Started</th><th className="px-3 py-2">Changes</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {runs.map((r) => (
            <tr key={r.runId}>
              <td className="px-3 py-2">#{r.runId}</td>
              <td className="px-3 py-2">{r.mode}</td>
              <td className="px-3 py-2">{r.status}</td>
              <td className="px-3 py-2">{formatDateTime(r.startedAt)}</td>
              <td className="px-3 py-2 font-mono text-xs text-slate-600">
                {Object.entries(r.counts).map(([k, v]) => `${k}=${v}`).join(", ") || r.message || "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
