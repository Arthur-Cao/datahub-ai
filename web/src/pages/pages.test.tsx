import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { item, mockApi, overviewFixture, renderApp, searchResult, tableFixture } from "../test/utils";
import { readSearchParams, tableLink } from "./CatalogPage";

const searchCalls = (fetchMock: ReturnType<typeof mockApi>) =>
  fetchMock.mock.calls.map(([u]) => new URL(String(u))).filter((u) => u.pathname === "/api/search");

describe("catalog page", () => {
  it("shows results with badges and hides restricted definitions", async () => {
    mockApi({
      "/api/catalog/overview": () => ({ body: overviewFixture }),
      "/api/search": () => ({ body: searchResult([
        item({}),
        item({ objectType: "COLUMN", fullName: "ecommerce_dev.customer.customer_info.email", schemaName: "customer",
               tableName: "customer_info", columnName: "email", businessName: "Email", businessDefinition: null,
               definitionRestricted: true, sensitivity: "RESTRICTED" }),
      ]) }),
    });
    renderApp("/");
    expect(await screen.findByText("Customer Order")).toBeInTheDocument();
    expect(screen.getByText("2 results")).toBeInTheDocument();
    expect(screen.getByText(/Restricted — definition hidden/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Email" })).toHaveAttribute("href", "/tables/ecommerce_dev.customer.customer_info#col-email");
  });

  it("puts the search term and filters in the URL and the request", async () => {
    const fetchMock = mockApi({
      "/api/catalog/overview": () => ({ body: overviewFixture }),
      "/api/search": () => ({ body: searchResult([item({})]) }),
    });
    const { location } = renderApp("/");
    await screen.findByText("Customer Order");

    await userEvent.type(screen.getByRole("searchbox"), "order");
    await waitFor(() => expect(location.current).toBe("/?q=order"));
    await waitFor(() => expect(searchCalls(fetchMock).some((u) => u.searchParams.get("q") === "order")).toBe(true));

    await userEvent.selectOptions(screen.getByLabelText("Domain"), "Sales");
    await waitFor(() => expect(location.current).toBe("/?q=order&domain=Sales"));
    const last = searchCalls(fetchMock).at(-1)!;
    expect([last.searchParams.get("q"), last.searchParams.get("domain")]).toEqual(["order", "Sales"]);
  });

  it("restores state from a shared URL and resets to page 1 on a new filter", async () => {
    const fetchMock = mockApi({
      "/api/catalog/overview": () => ({ body: overviewFixture }),
      "/api/search": () => ({ body: searchResult([item({})], { total: 80, page: 2 }) }),
    });
    const { location } = renderApp("/?q=refund&status=DRIFTED&page=2");
    expect(await screen.findByRole("searchbox")).toHaveValue("refund");
    await screen.findByText("Customer Order");
    const first = searchCalls(fetchMock)[0]!;
    expect(Object.fromEntries(first.searchParams)).toMatchObject({ q: "refund", status: "DRIFTED", page: "2" });

    await userEvent.selectOptions(screen.getByLabelText("Type"), "COLUMN");
    await waitFor(() => expect(location.current).toBe("/?q=refund&status=DRIFTED&type=COLUMN"));
  });

  it("shows an empty state", async () => {
    mockApi({
      "/api/catalog/overview": () => ({ body: overviewFixture }),
      "/api/search": () => ({ body: searchResult([]) }),
    });
    renderApp("/?q=nothing");
    expect(await screen.findByText(/No tables or columns match/)).toBeInTheDocument();
  });

  it("shows the API's error message", async () => {
    mockApi({
      "/api/catalog/overview": () => ({ body: overviewFixture }),
      "/api/search": () => ({ status: 400, body: { error: { code: "INVALID_REQUEST", message: "invalid query parameters" } } }),
    });
    renderApp("/?q=x");
    expect(await screen.findByRole("alert")).toHaveTextContent("invalid query parameters");
  });

  it("ignores invalid URL values", () => {
    const p = readSearchParams(new URLSearchParams("type=VIEW&status=BAD&page=-3&q=x"));
    expect(p).toMatchObject({ type: undefined, status: undefined, page: 1, q: "x" });
    expect(tableLink({ catalogName: "c", schemaName: "s", tableName: "t", columnName: null })).toBe("/tables/c.s.t");
  });
});

describe("table page", () => {
  it("compares the approved definition with the Unity Catalog comment when drifted", async () => {
    mockApi({ "/api/tables/": () => ({ body: tableFixture }) });
    renderApp("/tables/ecommerce_dev.sales.customer_order");
    expect(await screen.findByRole("heading", { name: "Customer Order" })).toBeInTheDocument();
    expect(screen.getByText("Approved definition (DataHub)").parentElement).toHaveTextContent("New approved definition.");
    expect(screen.getByText("Current Unity Catalog comment").parentElement).toHaveTextContent("Old comment in Unity Catalog.");
    expect(screen.getByText("v2")).toBeInTheDocument();
    const rows = screen.getAllByRole("row");
    expect(within(rows[2]!).getByText(/Restricted — definition hidden/)).toBeInTheDocument();
  });

  it("highlights the column from the URL hash", async () => {
    mockApi({ "/api/tables/": () => ({ body: tableFixture }) });
    renderApp("/tables/ecommerce_dev.sales.customer_order#col-order_id");
    await screen.findByText("Order ID");
    expect(document.getElementById("col-order_id")).toHaveClass("bg-amber-50");
  });

  it("shows a not-found page for an unknown table", async () => {
    mockApi({ "/api/tables/": () => ({ status: 404, body: { error: { code: "NOT_FOUND", message: "not found" } } }) });
    renderApp("/tables/ecommerce_dev.sales.nope");
    expect(await screen.findByRole("heading", { name: "Table not found" })).toBeInTheDocument();
  });
});

describe("overview page", () => {
  it("shows status counts linking to the filtered catalog and warns about a failed sync", async () => {
    mockApi({
      "/api/catalog/overview": () => ({ body: overviewFixture }),
      "/api/sync-runs": () => ({ body: { items: [overviewFixture.lastSync, overviewFixture.lastSuccessfulSync] } }),
    });
    renderApp("/overview");
    expect(await screen.findByRole("alert")).toHaveTextContent(/run #4 ended FAILED: TimeoutError/);
    const drifted = screen.getAllByRole("link").find((a) => a.getAttribute("href") === "/?type=TABLE&status=DRIFTED");
    expect(drifted).toHaveTextContent("1Drifted");
    expect(await screen.findByText("tables_unchanged=16")).toBeInTheDocument();
  });
});

describe("network failure", () => {
  it("explains that the API is not reachable", async () => {
    const { vi } = await import("vitest");
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    renderApp("/overview");
    expect(await screen.findByRole("alert")).toHaveTextContent(/not reachable/);
  });
});
