import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { Link, useLocation, useParams } from "react-router";
import { ApiError, api } from "../api/client";
import type { TableDetail } from "../api/types";
import { useCan } from "../auth";
import { SensitivityBadge, StatusBadge, statusHelp } from "../components/Badges";
import { ErrorMessage, Loading, RestrictedNote } from "../components/Feedback";
import { formatDateTime } from "../hooks";
import { useTrack } from "../tracking";

export function TablePage() {
  const { fullName = "" } = useParams();
  const { hash } = useLocation();
  const query = useQuery({ queryKey: ["table", fullName], queryFn: () => api.table(fullName), retry: false });

  // Behaviour tracking (Phase 6): the table once it has loaded, and the column a deep link points to.
  const column = hash.startsWith("#col-")
    ? query.data?.columns.find((c) => c.columnName === hash.slice("#col-".length)) : undefined;
  useTrack(query.data ? { actionType: "VIEW_TABLE", fullName: query.data.table.fullName } : null);
  useTrack(column ? { actionType: "VIEW_COLUMN", fullName: column.fullName } : null);

  // Deep link from a column search result: scroll to and highlight that column.
  useEffect(() => {
    if (query.data && hash) document.getElementById(hash.slice(1))?.scrollIntoView?.({ block: "center" });
  }, [query.data, hash]);

  if (query.isPending) return <Loading />;
  if (query.isError) {
    if (query.error instanceof ApiError && query.error.status === 404) {
      return (
        <div className="space-y-3">
          <h1 className="text-xl font-semibold">Table not found</h1>
          <p className="text-sm text-slate-600">No table named <code>{fullName}</code> exists in the catalog.</p>
          <Link to="/" className="text-sm font-medium text-indigo-600 hover:underline">Back to the catalog</Link>
        </div>
      );
    }
    return <ErrorMessage error={query.error} />;
  }
  return <TableView detail={query.data} highlight={hash.slice(1)} />;
}

function TableView({ detail, highlight }: { detail: TableDetail; highlight: string }) {
  const { table, columns } = detail;
  const outOfSync = table.syncStatus === "DRIFTED" || table.syncStatus === "NOT_PUBLISHED";
  const canPropose = useCan("change-request:create");
  const proposeLink = (type: "TABLE" | "COLUMN", fullName: string) =>
    `/requests/new?type=${type}&object=${encodeURIComponent(fullName)}`;
  return (
    <div className="space-y-6">
      <nav className="text-sm text-slate-500">
        <Link to="/" className="hover:underline">Catalog</Link>
        {" / "}
        <Link to={`/?schema=${table.schemaName}`} className="hover:underline">{table.catalogName}.{table.schemaName}</Link>
        {" / "}
        <span className="text-slate-700">{table.tableName}</span>
      </nav>

      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-tight">{table.businessName ?? table.tableName}</h1>
          <StatusBadge status={table.syncStatus} />
          <SensitivityBadge sensitivity={table.sensitivity} />
          {canPropose && (
            <Link to={proposeLink("TABLE", table.fullName)}
                  className="ml-auto rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-100">
              Propose change
            </Link>
          )}
        </div>
        <p className="font-mono text-sm text-slate-500">{table.fullName}</p>
      </header>

      <dl className="grid grid-cols-2 gap-4 rounded-lg border border-slate-200 bg-white p-4 text-sm shadow-sm md:grid-cols-5">
        <Meta label="Domain" value={table.dataDomain} />
        <Meta label="Owner" value={table.dataOwner} />
        <Meta label="Table type" value={table.tableType} />
        <Meta label="Definition version" value={table.definitionVersion ? `v${table.definitionVersion}` : null} />
        <Meta label="UC last altered" value={formatDateTime(table.ucLastAltered)} />
      </dl>

      <section className="space-y-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500">Definition</h2>
        {outOfSync ? (
          <div className="grid gap-3 md:grid-cols-2">
            <DefinitionBox title="Approved definition (DataHub)" text={table.businessDefinition} tone="approved" />
            <DefinitionBox title="Current Unity Catalog comment" text={table.ucComment} tone="uc" />
            <p className="text-xs text-slate-500 md:col-span-2">{statusHelp(table.syncStatus)}</p>
          </div>
        ) : (
          <p className="rounded-lg border border-slate-200 bg-white p-4 text-slate-800 shadow-sm">
            {table.businessDefinition ?? <em className="text-slate-400">No approved definition yet.</em>}
          </p>
        )}
      </section>

      <section className="space-y-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500">Columns ({columns.length})</h2>
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-3 py-2">#</th>
                <th className="px-3 py-2">Column</th>
                <th className="px-3 py-2">Type</th>
                <th className="px-3 py-2">Sensitivity</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Definition</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {columns.map((c) => {
                const id = `col-${c.columnName}`;
                const drifted = c.syncStatus === "DRIFTED" && !c.definitionRestricted;
                return (
                  <tr key={c.fullName} id={id} className={`align-top ${id === highlight ? "bg-amber-50" : ""}`}>
                    <td className="px-3 py-2 text-slate-400">{c.ordinalPosition ?? "—"}</td>
                    <td className="px-3 py-2">
                      <div className="font-medium">{c.businessName ?? c.columnName}</div>
                      <div className="font-mono text-xs text-slate-500">{c.columnName}</div>
                    </td>
                    <td className="px-3 py-2 font-mono text-xs text-slate-600">{c.dataType ?? "—"}</td>
                    <td className="px-3 py-2"><SensitivityBadge sensitivity={c.sensitivity} /></td>
                    <td className="px-3 py-2"><StatusBadge status={c.syncStatus} /></td>
                    <td className="max-w-lg px-3 py-2 text-slate-700">
                      {c.definitionRestricted ? <RestrictedNote /> : (c.businessDefinition ?? <em className="text-slate-400">No definition</em>)}
                      {canPropose && !c.definitionRestricted && (
                        <Link to={proposeLink("COLUMN", c.fullName)} aria-label={`Propose change to ${c.columnName}`}
                              className="ml-2 text-xs font-medium text-indigo-600 hover:underline">Propose</Link>
                      )}
                      {drifted && (
                        <div className="mt-1 text-xs text-amber-800">
                          <span className="font-semibold">In Unity Catalog:</span> {c.ucComment ?? "(no comment)"}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

function Meta({ label, value }: { label: string; value: string | null }) {
  return (
    <div>
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="mt-1 text-slate-900">{value ?? "—"}</dd>
    </div>
  );
}

function DefinitionBox({ title, text, tone }: { title: string; text: string | null; tone: "approved" | "uc" }) {
  const colors = tone === "approved" ? "border-emerald-200 bg-emerald-50" : "border-amber-200 bg-amber-50";
  return (
    <div className={`rounded-lg border p-4 ${colors}`}>
      <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-600">{title}</h3>
      <p className="text-sm text-slate-800">{text ?? <em className="text-slate-500">(none)</em>}</p>
    </div>
  );
}
