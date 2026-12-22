import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { vi } from "vitest";
import { App } from "../App";
import type { Overview, SearchItem, SearchResult, TableDetail } from "../api/types";

/** Render the whole app at `url`, with a fresh query cache and no retries. Exposes the current location. */
export function renderApp(url: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const location = { current: url };
  function LocationProbe() {
    const l = useLocation();
    location.current = `${l.pathname}${l.search}${l.hash}`;
    return null;
  }
  const result = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[url]}>
        <App />
        <Routes><Route path="*" element={<LocationProbe />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...result, location };
}

type Handler = (url: URL) => { status?: number; body: unknown };

/** Replace `fetch` with a router over request paths; returns the mock to inspect calls. */
export function mockApi(handlers: Record<string, Handler>) {
  const mock = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input));
    const entry = Object.entries(handlers).find(([prefix]) => url.pathname.startsWith(prefix));
    const { status = 200, body } = entry ? entry[1](url) : { status: 404, body: { error: { code: "NOT_FOUND", message: "unknown" } } };
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}

export const overviewFixture: Overview = {
  counts: {
    TABLE: { IN_SYNC: 15, NOT_PUBLISHED: 0, DRIFTED: 1, UNDOCUMENTED: 0, ORPHANED: 0 },
    COLUMN: { IN_SYNC: 230, NOT_PUBLISHED: 0, DRIFTED: 3, UNDOCUMENTED: 0, ORPHANED: 0 },
  },
  facets: {
    domains: ["Customer", "Sales"],
    schemas: [{ catalogName: "ecommerce_dev", schemaName: "customer" }, { catalogName: "ecommerce_dev", schemaName: "sales" }],
    sensitivities: ["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED"],
  },
  lastSync: { runId: 4, mode: "INCREMENTAL", status: "FAILED", startedAt: "2026-12-21T10:00:00Z",
              finishedAt: "2026-12-21T10:00:01Z", counts: {}, message: "TimeoutError: warehouse did not respond" },
  lastSuccessfulSync: { runId: 3, mode: "FULL", status: "SUCCEEDED", startedAt: "2026-12-21T09:00:00Z",
                        finishedAt: "2026-12-21T09:00:02Z", counts: { tables_unchanged: 16 }, message: null },
};

export function item(overrides: Partial<SearchItem>): SearchItem {
  return {
    objectType: "TABLE", fullName: "ecommerce_dev.sales.customer_order", catalogName: "ecommerce_dev",
    schemaName: "sales", tableName: "customer_order", columnName: null, dataType: null,
    businessName: "Customer Order", businessDefinition: "One row per customer order.", definitionRestricted: false,
    dataDomain: "Sales", dataOwner: "Sales Analytics Team", sensitivity: "INTERNAL", syncStatus: "IN_SYNC",
    ...overrides,
  };
}

export function searchResult(items: SearchItem[], overrides: Partial<SearchResult> = {}): SearchResult {
  return { items, total: items.length, totalCapped: false, page: 1, pageSize: 25, ...overrides };
}

export const tableFixture: TableDetail = {
  table: { ...item({ syncStatus: "DRIFTED", businessDefinition: "New approved definition." }),
           tableType: "MANAGED", ucComment: "Old comment in Unity Catalog.", ucLastAltered: "2026-12-01T00:00:00Z",
           definitionVersion: 2 },
  columns: [
    { ...item({ objectType: "COLUMN", fullName: "ecommerce_dev.sales.customer_order.order_id", columnName: "order_id",
                dataType: "BIGINT", businessName: "Order ID", businessDefinition: "Unique order identifier." }),
      ordinalPosition: 1, ucComment: "Unique order identifier.", definitionVersion: 1 },
    { ...item({ objectType: "COLUMN", fullName: "ecommerce_dev.sales.customer_order.customer_email",
                columnName: "customer_email", dataType: "STRING", businessName: "Customer Email", businessDefinition: null,
                definitionRestricted: true, sensitivity: "RESTRICTED" }),
      ordinalPosition: 2, ucComment: null, definitionVersion: 1 },
  ],
};
