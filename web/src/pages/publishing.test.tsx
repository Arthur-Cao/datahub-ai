import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { CurrentUser, PublishJob, PublishJobList } from "../api/types";
import { businessUser, mockApi, renderApp } from "../test/utils";

const governance: CurrentUser = { userId: "U010", username: "linda.wolfe", department: "Data Governance",
  role: "DATA_GOVERNANCE_OFFICER", canSeeRestricted: true,
  permissions: ["metadata:read-restricted", "change-request:create", "change-request:review", "publish:retry", "audit:read"] };

const job = (overrides: Partial<PublishJob>): PublishJob => ({
  jobId: 1, objectType: "COLUMN", fullName: "ecommerce_dev.sales.customer_order.order_id", definitionVersion: 2,
  status: "PUBLISHED", attempts: 1, nextAttemptAt: "2026-12-22T09:00:00Z", lastError: null, previousComment: null,
  requestId: 7, createdAt: "2026-12-22T09:00:00Z", finishedAt: "2026-12-22T09:01:00Z", ...overrides,
});

const list: PublishJobList = {
  items: [job({ jobId: 2, status: "FAILED", attempts: 5, lastError: "transient error (attempt 5/5): timeout", finishedAt: null }),
          job({ jobId: 1, objectType: "TABLE", fullName: "ecommerce_dev.sales.customer_order", requestId: null })],
  total: 2, page: 1, pageSize: 25,
  counts: { PENDING: 0, PUBLISHED: 1, SKIPPED_UNCHANGED: 0, SUPERSEDED: 0, FAILED: 1 },
};

describe("publishing page", () => {
  it("lists jobs with their outcome and retries a failed one", async () => {
    const fetchMock = mockApi({
      "/api/publish-jobs/2/retry": () => ({ body: { jobId: 2, status: "PENDING" } }),
      "/api/publish-jobs": () => ({ body: list }),
    }, { user: governance });
    renderApp("/publishing");
    const failedRow = (await screen.findByText("#2")).closest("tr")!;
    expect(within(failedRow).getByText("Failed")).toBeInTheDocument();
    expect(within(failedRow).getByText(/attempt 5\/5/)).toBeInTheDocument();
    expect(within(failedRow).getByRole("link", { name: "#7" })).toHaveAttribute("href", "/requests/7");
    expect(screen.getByText("bulk (CLI)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Failed (1)" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Retry job/ })).toHaveLength(1);   // only the FAILED job

    await userEvent.click(screen.getByRole("button", { name: "Retry job 2" }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u, i]) =>
      new URL(String(u)).pathname === "/api/publish-jobs/2/retry" && i?.method === "POST")).toBe(true));
  });

  it("is not offered to a Business User", async () => {
    const fetchMock = mockApi({ "/api/publish-jobs": () => ({ body: list }) }, { user: businessUser });
    renderApp("/publishing");
    expect(await screen.findByText(/Only Data Governance Officers and Administrators/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Publishing" })).toBeNull();
    expect(fetchMock.mock.calls.some(([u]) => new URL(String(u)).pathname === "/api/publish-jobs")).toBe(false);
  });

  it("shows the Publishing link to a Data Governance Officer", async () => {
    mockApi({ "/api/publish-jobs": () => ({ body: list }) }, { user: governance });
    renderApp("/publishing");
    expect(await screen.findByRole("link", { name: "Publishing" })).toHaveAttribute("href", "/publishing");
  });
});
