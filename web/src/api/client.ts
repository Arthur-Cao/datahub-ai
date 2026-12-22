import type { Overview, SearchParams, SearchResult, SyncRun, TableDetail } from "./types";

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) {
    super(message);
  }
}

async function getJson<T>(path: string, params: Record<string, string | number | undefined> = {}): Promise<T> {
  const url = new URL(path, window.location.origin);
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") url.searchParams.set(key, String(value));
  }
  const res = await fetch(url, { headers: { Accept: "application/json" } });
  const body: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const error = (body as { error?: { code?: string; message?: string } } | null)?.error;
    throw new ApiError(res.status, error?.code ?? "HTTP_ERROR", error?.message ?? res.statusText);
  }
  return body as T;
}

export const api = {
  overview: () => getJson<Overview>("/api/catalog/overview"),
  search: (p: SearchParams) => getJson<SearchResult>("/api/search", { ...p }),
  table: (fullName: string) => getJson<TableDetail>(`/api/tables/${encodeURIComponent(fullName)}`),
  syncRuns: (limit = 10) => getJson<{ items: SyncRun[] }>("/api/sync-runs", { limit }),
};
