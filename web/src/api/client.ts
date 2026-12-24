import type {
  ActivityEvent, AssistantAnswer, AssistantSummary, ChangeRequest, CurrentUser, Decisions, Notifications, ObjectType, Overview, PopularList,
  PublishJobList, PublishJobStatus,
  RecentTable, RecommendationList, RequestList, RequestScope, RequestStatus, SearchParams, SearchResult, SyncRun, TableDetail,
} from "./types";

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) {
    super(message);
  }
}

/** Same-origin requests only (the Vite proxy forwards /api), so the session cookie is sent automatically. */
async function request<T>(method: "GET" | "POST" | "PATCH", path: string,
                          { params = {}, body, keepalive }: { params?: Record<string, string | number | undefined>;
                                                              body?: unknown; keepalive?: boolean } = {}): Promise<T> {
  const url = new URL(path, window.location.origin);
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") url.searchParams.set(key, String(value));
  }
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body),
                                 ...(keepalive ? { keepalive } : {}) });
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

  requests: (p: { scope: RequestScope; status?: RequestStatus; page?: number }) =>
    get<RequestList>("/api/change-requests", { ...p }),
  request: (id: number) => get<ChangeRequest>(`/api/change-requests/${id}`),
  createRequest: (body: { objectType: ObjectType; fullName: string; proposed: Record<string, string>;
                          justification?: string; submit?: boolean }) =>
    request<ChangeRequest>("POST", "/api/change-requests", { body }),
  editRequest: (id: number, body: { version: number; proposed: Record<string, string>; justification?: string | null }) =>
    request<ChangeRequest>("PATCH", `/api/change-requests/${id}`, { body }),
  requestAction: (id: number, action: "submit" | "withdraw" | "approve" | "reject",
                  body: { version: number; comment?: string }) =>
    request<ChangeRequest>("POST", `/api/change-requests/${id}/${action}`, { body }),
  notifications: () => get<Notifications>("/api/notifications"),
  /** Dismiss the decisions shown, up to the newest one displayed (ADR-042). */
  decisionsSeen: (upTo: string) =>
    request<Decisions>("POST", "/api/notifications/decisions/seen", { body: { upTo } }),

  publishJobs: (p: { status?: PublishJobStatus; page?: number }) => get<PublishJobList>("/api/publish-jobs", { ...p }),
  retryPublishJob: (id: number) =>
    request<{ jobId: number; status: string }>("POST", `/api/publish-jobs/${id}/retry`, { body: {} }),

  /** keepalive: the request completes even if the user navigates away straight after. */
  track: (event: ActivityEvent) => request<void>("POST", "/api/activity", { body: event, keepalive: true }),
  recentTables: (limit = 8) => get<{ items: RecentTable[] }>("/api/activity/recent", { limit }),
  popularTables: (days = 30, limit = 8) => get<PopularList>("/api/activity/popular", { days, limit }),
  recommendations: (limit = 5) => get<RecommendationList>("/api/recommendations", { limit }),

  ask: (question: string) => request<AssistantAnswer>("POST", "/api/assistant/ask", { body: { question } }),
  summarize: (question: string) =>
    request<AssistantSummary>("POST", "/api/assistant/summarize", { body: { question } }),
};
