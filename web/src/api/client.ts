import type { CurrentUser, Overview, SearchParams, SearchResult, SyncRun, TableDetail } from "./types";

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) {
    super(message);
  }
}

/** Same-origin requests only (the Vite proxy forwards /api), so the session cookie is sent automatically. */
async function request<T>(method: "GET" | "POST", path: string,
                          { params = {}, body }: { params?: Record<string, string | number | undefined>; body?: unknown } = {}): Promise<T> {
  const url = new URL(path, window.location.origin);
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") url.searchParams.set(key, String(value));
  }
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (res.status === 204) return undefined as T;
  const json: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const error = (json as { error?: { code?: string; message?: string } } | null)?.error;
    throw new ApiError(res.status, error?.code ?? "HTTP_ERROR", error?.message ?? res.statusText);
  }
  return json as T;
}

const get = <T>(path: string, params?: Record<string, string | number | undefined>) => request<T>("GET", path, { params });

export const api = {
  /** The signed-in user, or null when there is no valid session. */
  me: async (): Promise<CurrentUser | null> => {
    try {
      return (await get<{ user: CurrentUser }>("/api/auth/me")).user;
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) return null;
      throw e;
    }
  },
  login: async (username: string, password: string) =>
    (await request<{ user: CurrentUser }>("POST", "/api/auth/login", { body: { username, password } })).user,
  logout: () => request<void>("POST", "/api/auth/logout"),
  overview: () => get<Overview>("/api/catalog/overview"),
  search: (p: SearchParams) => get<SearchResult>("/api/search", { ...p }),
  table: (fullName: string) => get<TableDetail>(`/api/tables/${encodeURIComponent(fullName)}`),
  syncRuns: (limit = 10) => get<{ items: SyncRun[] }>("/api/sync-runs", { limit }),
};
