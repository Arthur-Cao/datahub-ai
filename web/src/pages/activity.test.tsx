import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { PopularList, RecentTable, RecommendationList } from "../api/types";
import { reasonText } from "../components/ActivityPanels";
import { mockApi, overviewFixture, renderApp, searchResult, tableFixture } from "../test/utils";
import { track } from "../tracking";

const recent: RecentTable[] = [{
  fullName: "ecommerce_dev.sales.customer_order", catalogName: "ecommerce_dev", schemaName: "sales",
  tableName: "customer_order", businessName: "Customer Order", dataDomain: "Sales", syncStatus: "IN_SYNC",
  lastViewedAt: "2026-12-22T09:00:00Z",
}];
const popular: PopularList = { days: 30, minViewers: 2, items: [{
  fullName: "ecommerce_dev.customer.customer_info", catalogName: "ecommerce_dev", schemaName: "customer",
  tableName: "customer_info", businessName: "Customer Information", dataDomain: "Customer", syncStatus: "IN_SYNC",
  viewers: 12, views: 40,
}] };

const catalogHandlers = {
  "/api/catalog/overview": () => ({ body: overviewFixture }),
  "/api/search": () => ({ body: searchResult([]) }),
  "/api/activity/recent": () => ({ body: { items: recent } }),
  "/api/activity/popular": () => ({ body: popular }),
  "/api/activity": () => ({ status: 204 }),
};

/** Bodies of the tracking requests sent so far. */
function tracked(fetchMock: ReturnType<typeof mockApi>): unknown[] {
  return fetchMock.mock.calls
    .filter(([u, init]) => new URL(String(u)).pathname === "/api/activity" && init?.method === "POST")
    .map(([, init]) => JSON.parse(String(init!.body)));
}

describe("activity panels", () => {
  it("show recently viewed and popular tables on the catalog start page", async () => {
    mockApi(catalogHandlers);
    renderApp("/");
    const recentPanel = await screen.findByRole("region", { name: "Recently viewed tables" });
    expect(await within(recentPanel).findByRole("link", { name: "Customer Order" }))
      .toHaveAttribute("href", "/tables/ecommerce_dev.sales.customer_order");
    const popularPanel = screen.getByRole("region", { name: "Popular datasets" });
    expect(await within(popularPanel).findByText("12 people · 40 views")).toBeInTheDocument();
    expect(within(popularPanel).getByRole("link", { name: "Customer Information" })).toBeInTheDocument();
  });

  it("show empty states, and are hidden while searching", async () => {
    mockApi({ ...catalogHandlers, "/api/activity/recent": () => ({ body: { items: [] } }),
              "/api/activity/popular": () => ({ body: { ...popular, items: [] } }) });
    const { unmount } = renderApp("/");
    expect(await screen.findByText("Tables you open appear here.")).toBeInTheDocument();
    expect(await screen.findByText("Not enough activity yet.")).toBeInTheDocument();
    unmount();

    renderApp("/?q=customer");
    await screen.findByText(/No tables or columns match/);
    expect(screen.queryByRole("region", { name: "Recently viewed tables" })).toBeNull();
  });
});

describe("behaviour tracking", () => {
  it("tracks a table view and the deep-linked column, without any user id", async () => {
    const fetchMock = mockApi({ "/api/tables/": () => ({ body: tableFixture }), "/api/activity": () => ({ status: 204 }) });
    renderApp("/tables/ecommerce_dev.sales.customer_order#col-order_id");
    await screen.findByText("Order ID");
    await waitFor(() => expect(tracked(fetchMock)).toEqual([
      { actionType: "VIEW_TABLE", fullName: "ecommerce_dev.sales.customer_order" },
      { actionType: "VIEW_COLUMN", fullName: "ecommerce_dev.sales.customer_order.order_id" },
    ]));
  });

  it("does not track a column the table does not have", async () => {
    const fetchMock = mockApi({ "/api/tables/": () => ({ body: tableFixture }), "/api/activity": () => ({ status: 204 }) });
    renderApp("/tables/ecommerce_dev.sales.customer_order#col-nope");
    await screen.findByText("Order ID");
    await waitFor(() => expect(tracked(fetchMock)).toHaveLength(1));
    expect(tracked(fetchMock)[0]).toMatchObject({ actionType: "VIEW_TABLE" });
  });

  it("never breaks the page when tracking fails", async () => {
    mockApi({ "/api/tables/": () => ({ body: tableFixture }),
              "/api/activity": () => ({ status: 500, body: { error: { code: "INTERNAL_ERROR", message: "x" } } }) });
    renderApp("/tables/ecommerce_dev.sales.customer_order");
    expect(await screen.findByRole("heading", { name: "Customer Order" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("tracks a settled search term, but not a one-letter one", async () => {
    const fetchMock = mockApi(catalogHandlers);
    const { unmount } = renderApp("/?q=customer");
    await waitFor(() => expect(tracked(fetchMock)).toEqual([{ actionType: "SEARCH", keyword: "customer" }]));
    unmount();
    renderApp("/?q=c");
    await screen.findByText(/No tables or columns match/);
    expect(tracked(fetchMock)).toHaveLength(1);
  });

  it("sends an identical event only once in a short window (StrictMode, re-renders)", async () => {
    const fetchMock = mockApi({ "/api/activity": () => ({ status: 204 }) });
    const event = { actionType: "VIEW_TABLE", fullName: "a.b.c" } as const;
    expect(await track(event)).toBe(true);
    expect(await track(event)).toBe(false);
    expect(await track({ ...event, fullName: "a.b.d" })).toBe(true);
    expect(tracked(fetchMock)).toHaveLength(2);
  });
});

const recommendations: RecommendationList = { generatedAt: "2026-12-22T08:00:00Z", items: [
  { ...popular.items[0]!, rank: 1, strategy: "ITEM_CF",
    reason: { code: "SIMILAR_TO_VIEWED", table: "ecommerce_dev.sales.customer_order", tableBusinessName: "Customer Order",
              domain: null } },
  { fullName: "ecommerce_dev.finance.invoice", catalogName: "ecommerce_dev", schemaName: "finance", tableName: "invoice",
    businessName: null, dataDomain: "Finance", syncStatus: "IN_SYNC", rank: 2, strategy: "RULE",
    reason: { code: "POPULAR_IN_DOMAIN", table: null, tableBusinessName: null, domain: "Finance" } },
] };

describe("recommendations panel", () => {
  it("shows recommendations with their reason and tracks a click", async () => {
    const fetchMock = mockApi({ ...catalogHandlers, "/api/recommendations": () => ({ body: recommendations }),
                                "/api/tables/": () => ({ body: tableFixture }) });
    renderApp("/");
    const panel = await screen.findByRole("region", { name: "Recommended tables" });
    expect(await within(panel).findByText("Because you viewed Customer Order")).toBeInTheDocument();
    expect(within(panel).getByText("You often use Finance data")).toBeInTheDocument();
    await userEvent.click(within(panel).getByRole("link", { name: "Customer Information" }));
    await waitFor(() => expect(tracked(fetchMock)).toContainEqual(
      { actionType: "CLICK_RECOMMENDATION", fullName: "ecommerce_dev.customer.customer_info" }));
  });

  it("explains an empty list", async () => {
    mockApi({ ...catalogHandlers, "/api/recommendations": () => ({ body: { generatedAt: null, items: [] } }) });
    renderApp("/");
    expect(await screen.findByText("Recommendations appear after the next batch run.")).toBeInTheDocument();
  });

  it("turns every reason code into words", () => {
    const base = { table: null, tableBusinessName: null, domain: null };
    expect(reasonText({ ...base, code: "SIMILAR_TO_VIEWED", table: "c.s.order_items" })).toBe("Because you viewed order_items");
    expect(reasonText({ ...base, code: "POPULAR_IN_DEPARTMENT" })).toBe("Popular in your department");
    expect(reasonText({ ...base, code: "POPULAR_IN_DOMAIN", domain: "Sales" })).toBe("You often use Sales data");
    expect(reasonText({ ...base, code: "POPULAR_OVERALL" })).toBe("Popular across the catalog");
    expect(reasonText({ ...base, code: "SIMILAR_CONTENT", table: "c.s.refund_history", tableBusinessName: "Refund History" }))
      .toBe("Similar in content to Refund History");
  });
});
