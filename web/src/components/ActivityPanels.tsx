import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import type { ActivityTable, Recommendation } from "../api/types";
import { formatDateTime } from "../hooks";
import { RECENT_KEY, track } from "../tracking";

const POPULAR_DAYS = 30;

/** Why a table is recommended, in words. Reasons are structured codes from the batch job (ADR-032). */
export function reasonText(r: Recommendation["reason"]): string {
  switch (r.code) {
    case "SIMILAR_TO_VIEWED":
      return `Because you viewed ${r.tableBusinessName ?? r.table?.split(".").at(-1) ?? "a similar table"}`;
    case "SIMILAR_CONTENT":
      return `Similar in content to ${r.tableBusinessName ?? r.table?.split(".").at(-1) ?? "a table you used"}`;
    case "POPULAR_IN_DEPARTMENT":
      return "Popular in your department";
    case "POPULAR_IN_DOMAIN":
      return `You often use ${r.domain} data`;
    default:
      return "Popular across the catalog";
  }
}

/**
 * "Recommended for you" (Phase 7), "Recently viewed" (the user's own tables) and "Popular datasets" (aggregate over
 * all users, Phase 6).
 */
export function ActivityPanels() {
  const recommended = useQuery({ queryKey: ["recommendations"], queryFn: () => api.recommendations() });
  const recent = useQuery({ queryKey: RECENT_KEY, queryFn: () => api.recentTables() });
  const popular = useQuery({ queryKey: ["activity", "popular", POPULAR_DAYS], queryFn: () => api.popularTables(POPULAR_DAYS) });

  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      <Panel title="Recommended for you" label="Recommended tables" pending={recommended.isPending}
             failed={recommended.isError}
             empty={recommended.data?.items.length === 0 ? "Recommendations appear after the next batch run." : null}>
        {recommended.data?.items.map((t) => (
          <TableRow key={t.fullName} table={t} detail={reasonText(t.reason)}
                    onOpen={() => void track({ actionType: "CLICK_RECOMMENDATION", fullName: t.fullName })} />
        ))}
      </Panel>
      <Panel title="Recently viewed" label="Recently viewed tables" pending={recent.isPending} failed={recent.isError}
             empty={recent.data?.items.length === 0 ? "Tables you open appear here." : null}>
        {recent.data?.items.map((t) => (
          <TableRow key={t.fullName} table={t} detail={`Viewed ${formatDateTime(t.lastViewedAt)}`} />
        ))}
      </Panel>
      <Panel title={`Popular in the last ${POPULAR_DAYS} days`} label="Popular datasets" pending={popular.isPending}
             failed={popular.isError}
             empty={popular.data?.items.length === 0 ? "Not enough activity yet." : null}>
        {popular.data?.items.map((t) => (
          <TableRow key={t.fullName} table={t}
                    detail={`${t.viewers} ${t.viewers === 1 ? "person" : "people"} · ${t.views} views`} />
        ))}
      </Panel>
    </div>
  );
}

function Panel({ title, label, pending, failed, empty, children }: {
  title: string; label: string; pending: boolean; failed: boolean; empty: string | null; children: ReactNode;
}) {
  return (
    <section aria-label={label} className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-500">{title}</h2>
      {pending ? <p className="text-sm text-slate-400">Loading…</p>
        : failed ? <p className="text-sm text-slate-400">Could not load this list.</p>
        : empty ? <p className="text-sm text-slate-500">{empty}</p>
        : <ul className="divide-y divide-slate-100">{children}</ul>}
    </section>
  );
}

function TableRow({ table, detail, onOpen }: { table: ActivityTable; detail: string; onOpen?: () => void }) {
  return (
    <li className="flex items-baseline justify-between gap-3 py-1.5">
      <div className="min-w-0">
        <Link to={`/tables/${table.fullName}`} onClick={onOpen} className="font-medium text-indigo-700 hover:underline">
          {table.businessName ?? table.tableName}
        </Link>
        <div className="truncate font-mono text-xs text-slate-500">{table.fullName}</div>
      </div>
      <span className="shrink-0 text-xs text-slate-500">{detail}</span>
    </li>
  );
}
