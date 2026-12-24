import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api/client";
import {
  OBJECT_TYPES, SENSITIVITIES, SYNC_STATUSES, type ObjectType, type SearchItem, type SearchParams, type Sensitivity,
  type SyncStatus,
} from "../api/types";
import { ActivityPanels } from "../components/ActivityPanels";
import { SensitivityBadge, StatusBadge, statusLabel } from "../components/Badges";
import { ErrorMessage, Loading, RestrictedNote } from "../components/Feedback";
import { DecisionBanner, ReviewQueueBanner } from "../components/Notifications";
import { formatTotal, Pagination } from "../components/Pagination";
import { useDebouncedValue } from "../hooks";
import { useTrack } from "../tracking";

const PAGE_SIZE = 25;
const FILTER_KEYS = ["type", "domain", "schema", "sensitivity", "status"] as const;
/** A search is tracked once its term has stayed in the URL this long, so partial terms typed on the way are not. */
export const SEARCH_SETTLE_MS = 1_500;

function oneOf<T extends string>(allowed: readonly T[], value: string | null): T | undefined {
  return value !== null && (allowed as readonly string[]).includes(value) ? (value as T) : undefined;
}

/** The URL is the single source of truth for search state, so results can be bookmarked, shared and reloaded. */
export function readSearchParams(params: URLSearchParams): SearchParams {
  const page = Number(params.get("page") ?? "1");
  return {
    q: params.get("q") || undefined,
    type: oneOf<ObjectType>(OBJECT_TYPES, params.get("type")),
    domain: params.get("domain") || undefined,
    schema: params.get("schema") || undefined,
    sensitivity: oneOf<Sensitivity>(SENSITIVITIES, params.get("sensitivity")),
    status: oneOf<SyncStatus>(SYNC_STATUSES, params.get("status")),
    page: Number.isInteger(page) && page > 0 ? page : 1,
    pageSize: PAGE_SIZE,
  };
}

export function tableLink(item: Pick<SearchItem, "catalogName" | "schemaName" | "tableName" | "columnName">): string {
  const table = `/tables/${item.catalogName}.${item.schemaName}.${item.tableName}`;
  return item.columnName ? `${table}#col-${item.columnName}` : table;
}

export function CatalogPage() {
  const [params, setParams] = useSearchParams();
  const search = readSearchParams(params);
  const [text, setText] = useState(search.q ?? "");
  const searchBox = useRef<HTMLInputElement>(null);
  const debouncedText = useDebouncedValue(text.trim());

  const update = (patch: Record<string, string | undefined>, replace = false) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    if (!("page" in patch)) next.delete("page");      // any new search or filter starts at page 1
    setParams(next, { replace });
  };

  // Typing updates the URL after a pause; navigating (back/forward) updates the input.
  useEffect(() => {
    if (debouncedText !== (search.q ?? "")) update({ q: debouncedText || undefined }, true);
  }, [debouncedText]);   // only when the debounced text changes, not on every URL change
  useEffect(() => {
    setText((current) => (current.trim() === (search.q ?? "") ? current : search.q ?? ""));
  }, [search.q]);

  const settledQ = useDebouncedValue(search.q?.trim() ?? "", SEARCH_SETTLE_MS);
  useTrack(settledQ.length >= 2 ? { actionType: "SEARCH", keyword: settledQ } : null);

  const overview = useQuery({ queryKey: ["overview"], queryFn: api.overview });
  const results = useQuery({
    queryKey: ["search", search],
    queryFn: () => api.search(search),
    placeholderData: keepPreviousData,     // keep showing the previous page while the next one loads
  });

  const facets = overview.data?.facets;
  const hasFilters = FILTER_KEYS.some((k) => params.get(k)) || Boolean(search.q);

  return (
    <div className="space-y-5">
      {hasFilters ? (
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-brand-900">Metadata catalog</h1>
          <p className="text-sm text-slate-600">Search tables and columns by name, business name or definition.</p>
        </div>
      ) : <Hero onSearch={() => searchBox.current?.focus()} />}

      <ReviewQueueBanner />
      <DecisionBanner />

      <div className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
        <label className="block">
          <span className="sr-only">Search</span>
          <input
            ref={searchBox}
            type="search"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Search, e.g. customer, order_amount, refund…"
            maxLength={100}
            className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm shadow-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-200"
          />
        </label>
        <div className="flex flex-wrap items-end gap-3">
          <Filter label="Type" value={search.type} onChange={(v) => update({ type: v })}
                  options={OBJECT_TYPES.map((t) => [t, t === "TABLE" ? "Tables" : "Columns"])} />
          <Filter label="Domain" value={search.domain} onChange={(v) => update({ domain: v })}
                  options={(facets?.domains ?? []).map((d) => [d, d])} />
          <Filter label="Schema" value={search.schema} onChange={(v) => update({ schema: v })}
                  options={(facets?.schemas ?? []).map((s) => [s.schemaName, `${s.catalogName}.${s.schemaName}`])} />
          <Filter label="Sensitivity" value={search.sensitivity} onChange={(v) => update({ sensitivity: v })}
                  options={SENSITIVITIES.map((s) => [s, s])} />
          <Filter label="Status" value={search.status} onChange={(v) => update({ status: v })}
                  options={SYNC_STATUSES.map((s) => [s, statusLabel(s)])} />
          {hasFilters && (
            <button type="button" onClick={() => { setText(""); setParams(new URLSearchParams()); }}
                    className="ml-auto text-sm font-medium text-brand-600 hover:underline">
              Clear all
            </button>
          )}
        </div>
      </div>

      {!hasFilters && <ActivityPanels />}

      {results.isPending ? <Loading /> : results.isError ? <ErrorMessage error={results.error} /> : (
        <section className="space-y-3" aria-busy={results.isFetching}>
          <p className="text-sm text-slate-600" aria-live="polite">
            {formatTotal(results.data.total, results.data.totalCapped)}
          </p>
          {results.data.items.length === 0 ? (
            <p className="rounded-lg border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
              No tables or columns match. Try a shorter term or remove a filter.
            </p>
          ) : (
            <ResultsTable items={results.data.items} />
          )}
          <Pagination page={results.data.page} pageSize={results.data.pageSize} total={results.data.total}
                      totalCapped={results.data.totalCapped}
                      onPageChange={(page) => update({ page: page > 1 ? String(page) : undefined })} />
        </section>
      )}
    </div>
  );
}

/** Start-page banner: what the catalog is for and the two main ways in. Decorative shapes are CSS only. */
function Hero({ onSearch }: { onSearch: () => void }) {
  const pill = "inline-flex items-center gap-2 rounded-full px-6 py-2.5 text-sm font-bold";
  return (
    <section className="relative overflow-hidden rounded-2xl bg-sand-100 px-8 py-10 md:px-12">
      <span aria-hidden="true" className="absolute -left-10 top-16 h-36 w-36 rounded-full bg-sand-50/80" />
      <span aria-hidden="true" className="absolute left-24 top-6 h-12 w-12 rounded-full bg-brand-100" />
      <span aria-hidden="true" className="absolute -bottom-20 right-10 h-56 w-56 rounded-full bg-brand-200/50" />
      <span aria-hidden="true" className="absolute -right-8 top-6 h-24 w-24 rounded-full bg-accent-300/60" />
      <div className="relative max-w-2xl">
        <p className="text-sm font-bold uppercase tracking-wider text-brand-700">Metadata catalog</p>
        <h1 className="mt-2 text-4xl font-extrabold leading-tight tracking-tight text-slate-900 md:text-5xl">
          Find data you can trust
        </h1>
        <p className="mt-3 text-base text-slate-700">
          Search tables and columns by name, business name or definition. Every definition shown here was approved by
          data governance.
        </p>
        <div className="mt-6 flex flex-wrap gap-3">
          <button type="button" onClick={onSearch} className={`${pill} bg-brand-700 text-white hover:bg-brand-800`}>
            Search the catalog <span aria-hidden="true">›</span>
          </button>
          <Link to="/assistant" className={`${pill} border-2 border-brand-700 text-brand-700 hover:bg-white/60`}>
            Ask the assistant <span aria-hidden="true">›</span>
          </Link>
        </div>
      </div>
    </section>
  );
}

function Filter({ label, value, options, onChange }: {
  label: string; value: string | undefined; options: Array<[string, string]>; onChange: (v: string | undefined) => void;
}) {
  return (
    <label className="flex flex-col gap-1 text-xs font-medium text-slate-600">
      {label}
      <select
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value || undefined)}
        className="min-w-36 rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-900"
      >
        <option value="">All</option>
        {options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
      </select>
    </label>
  );
}

function ResultsTable({ items }: { items: SearchItem[] }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
      <table className="min-w-full divide-y divide-slate-200 text-sm">
        <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
          <tr>
            <th className="px-4 py-2">Name</th>
            <th className="px-4 py-2">Type</th>
            <th className="px-4 py-2">Domain</th>
            <th className="px-4 py-2">Sensitivity</th>
            <th className="px-4 py-2">Status</th>
            <th className="px-4 py-2">Definition</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {items.map((item) => (
            <tr key={item.fullName} className="align-top hover:bg-slate-50">
              <td className="px-4 py-2">
                <Link to={tableLink(item)} className="font-medium text-brand-700 hover:underline">
                  {item.businessName ?? (item.columnName ?? item.tableName)}
                </Link>
                <div className="font-mono text-xs text-slate-500">{item.fullName}</div>
              </td>
              <td className="px-4 py-2 text-slate-600">
                {item.objectType === "TABLE" ? "Table" : <>Column <span className="font-mono text-xs">{item.dataType}</span></>}
              </td>
              <td className="px-4 py-2 text-slate-600">{item.dataDomain ?? "—"}</td>
              <td className="px-4 py-2"><SensitivityBadge sensitivity={item.sensitivity} /></td>
              <td className="px-4 py-2"><StatusBadge status={item.syncStatus} /></td>
              <td className="max-w-md px-4 py-2 text-slate-700">
                {item.definitionRestricted ? <RestrictedNote /> : (
                  <span className="line-clamp-2">{item.businessDefinition ?? <em className="text-slate-400">No definition</em>}</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
