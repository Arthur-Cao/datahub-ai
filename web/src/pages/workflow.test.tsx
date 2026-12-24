import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { ChangeRequest, CurrentUser, DecisionItem, Decisions } from "../api/types";
import { businessUser, mockApi, renderApp, tableFixture } from "../test/utils";
import { parseTarget } from "./ProposePage";

const reviewer: CurrentUser = { userId: "U010", username: "linda.wolfe", department: "Data Governance",
  role: "DATA_GOVERNANCE_OFFICER", canSeeRestricted: true,
  permissions: ["metadata:read-restricted", "change-request:create", "change-request:review", "publish:retry", "audit:read"] };

const pending: ChangeRequest = {
  requestId: 7, objectType: "COLUMN", fullName: "ecommerce_dev.sales.customer_order.order_id", status: "PENDING_APPROVAL",
  version: 2, baseVersion: 1,
  currentValues: { businessName: "Order ID", businessDefinition: "Unique order identifier.", sensitivity: "INTERNAL" },
  proposedValues: { businessName: "Order ID", businessDefinition: "Unique identifier of a customer order.", sensitivity: "INTERNAL" },
  definitionRestricted: false, justification: "Clearer wording.", requester: "jill.rhodes", requesterId: "U003",
  reviewer: null, reviewComment: null, externalRef: null, createdAt: "2026-12-22T09:00:00Z",
  submittedAt: "2026-12-22T09:05:00Z", reviewedAt: null, allowedActions: ["approve", "reject"], publishJob: null,
  hod: { username: "shawn.mckay", routing: "DEPARTMENT_HEAD", approvedAt: "2026-12-22T09:20:00Z", comment: "OK for Supply Chain.",
         email: { status: "SENT", sentAt: "2026-12-22T09:06:00Z" } },
  history: [{ fromStatus: null, toStatus: "DRAFT", actor: "jill.rhodes", comment: null, occurredAt: "2026-12-22T09:00:00Z" },
            { fromStatus: "DRAFT", toStatus: "PENDING_APPROVAL", actor: "jill.rhodes", comment: null, occurredAt: "2026-12-22T09:05:00Z" }],
};

const callsTo = (fetchMock: ReturnType<typeof mockApi>, path: string) =>
  fetchMock.mock.calls.filter(([u]) => new URL(String(u)).pathname === path);

describe("proposing a change", () => {
  it("offers Propose links on the table page, except for restricted columns", async () => {
    mockApi({ "/api/tables/": () => ({ body: tableFixture }) });
    renderApp("/tables/ecommerce_dev.sales.customer_order");
    expect(await screen.findByRole("link", { name: "Propose change" }))
      .toHaveAttribute("href", "/requests/new?type=TABLE&object=ecommerce_dev.sales.customer_order");
    expect(screen.getByRole("link", { name: "Propose change to order_id" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Propose change to customer_email" })).toBeNull();
  });

  it("pre-fills the current values and submits the proposal for approval", async () => {
    const fetchMock = mockApi({
      "/api/tables/": () => ({ body: tableFixture }),
      "/api/change-requests": (url, init) => (init?.method === "POST" ? { status: 201, body: { ...pending, allowedActions: ["withdraw"] } }
                                                                       : { body: pending }),
    });
    const { location } = renderApp("/requests/new?type=COLUMN&object=ecommerce_dev.sales.customer_order.order_id");
    const definition = await screen.findByLabelText("Business definition");
    expect(definition).toHaveValue("Unique order identifier.");
    await userEvent.clear(definition);
    await userEvent.type(definition, "Unique identifier of a customer order.");
    await userEvent.click(screen.getByRole("button", { name: "Submit for approval" }));

    await waitFor(() => expect(location.current).toBe("/requests/7"));
    const [, init] = callsTo(fetchMock, "/api/change-requests").find(([, i]) => i?.method === "POST")!;
    expect(JSON.parse(String(init?.body))).toEqual({
      objectType: "COLUMN", fullName: "ecommerce_dev.sales.customer_order.order_id", submit: true,
      proposed: { businessName: "Order ID", businessDefinition: "Unique identifier of a customer order.", sensitivity: "INTERNAL" },
    });
  });

  it("locks a documented table's sensitivity (derived from its columns)", async () => {
    mockApi({ "/api/tables/": () => ({ body: tableFixture }) });
    renderApp("/requests/new?type=TABLE&object=ecommerce_dev.sales.customer_order");
    expect(await screen.findByLabelText(/Sensitivity/)).toBeDisabled();
    expect(screen.getByLabelText("Data domain")).toHaveValue("Sales");
  });

  it("only accepts well-formed object references from the URL", () => {
    expect(parseTarget("COLUMN", "c.s.t.col")).toEqual({ objectType: "COLUMN", fullName: "c.s.t.col", table: "c.s.t" });
    const bad: Array<[string, string | null]> = [["COLUMN", "c.s.t"], ["TABLE", "c.s.t.col"], ["VIEW", "c.s.t"],
                                                 ["TABLE", "c.s.T"], ["TABLE", null]];
    for (const [type, object] of bad) expect(parseTarget(type, object)).toBeNull();
  });
});

describe("reviewing a request", () => {
  it("highlights what changes and approves with the version the reviewer saw", async () => {
    const fetchMock = mockApi({
      "/api/change-requests/7/approve": () => ({ body: { ...pending, status: "APPROVED", version: 3, reviewer: "linda.wolfe", allowedActions: [],
        publishJob: { jobId: 12, status: "PENDING", definitionVersion: 2, attempts: 0, lastError: null,
                      createdAt: "2026-12-22T09:10:00Z", finishedAt: null } } }),
      "/api/change-requests/7": () => ({ body: pending }),
    }, { user: reviewer });
    renderApp("/requests/7");
    const row = (await screen.findByText("Definition")).closest("tr")!;
    expect(row).toHaveAttribute("data-changed", "true");
    expect(within(row).getByText("Unique identifier of a customer order.")).toBeInTheDocument();
    expect(screen.getByText("Business name").closest("tr")).not.toHaveAttribute("data-changed");

    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByText("Approved")).toBeInTheDocument();
    const [, init] = callsTo(fetchMock, "/api/change-requests/7/approve")[0]!;
    expect(JSON.parse(String(init?.body))).toEqual({ version: 2 });
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(screen.getByRole("region", { name: "Publishing" })).toHaveTextContent("Publish job #12 (definition v2) — Queued");
  });

  it("requires a comment to reject", async () => {
    const fetchMock = mockApi({
      "/api/change-requests/7/reject": () => ({ body: { ...pending, status: "REJECTED", allowedActions: [], reviewComment: "Too vague." } }),
      "/api/change-requests/7": () => ({ body: pending }),
    }, { user: reviewer });
    renderApp("/requests/7");
    const reject = await screen.findByRole("button", { name: "Reject" });
    expect(reject).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/Review comment/), "Too vague.");
    await userEvent.click(reject);
    expect(await screen.findByText("Rejected")).toBeInTheDocument();
    expect(JSON.parse(String(callsTo(fetchMock, "/api/change-requests/7/reject")[0]![1]?.body)))
      .toEqual({ version: 2, comment: "Too vague." });
  });

  it("explains a conflict when someone else acted first", async () => {
    mockApi({
      "/api/change-requests/7/approve": () => ({ status: 409, body: { error: { code: "INVALID_STATE", message: "cannot approve a request that is APPROVED" } } }),
      "/api/change-requests/7": () => ({ body: pending }),
    }, { user: reviewer });
    renderApp("/requests/7");
    await userEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("cannot approve a request that is APPROVED");
  });

  it("offers no review buttons to the requester", async () => {
    mockApi({ "/api/change-requests/7": () => ({ body: { ...pending, allowedActions: ["withdraw"] } }) });
    renderApp("/requests/7");
    expect(await screen.findByRole("button", { name: "Withdraw" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  });
});

describe("request lists", () => {
  const list = { items: [{ requestId: 7, objectType: "COLUMN", fullName: pending.fullName, status: "PENDING_APPROVAL",
                           version: 2, requester: "jill.rhodes", reviewer: null, createdAt: pending.createdAt,
                           submittedAt: pending.submittedAt, reviewedAt: null }], total: 1, page: 1, pageSize: 20 };

  it("shows the review queue only to reviewers", async () => {
    const fetchMock = mockApi({ "/api/change-requests": () => ({ body: list }) }, { user: reviewer });
    renderApp("/requests?scope=review");
    expect(await screen.findByRole("link", { name: "#7" })).toHaveAttribute("href", "/requests/7");
    expect(screen.getByRole("button", { name: "Review queue" })).toBeInTheDocument();
    expect(new URL(String(callsTo(fetchMock, "/api/change-requests")[0]![0])).searchParams.get("scope")).toBe("review");
  });

  it("falls back to my requests for a Business User", async () => {
    const fetchMock = mockApi({ "/api/change-requests": () => ({ body: list }) }, { user: businessUser });
    renderApp("/requests?scope=review");
    await screen.findByRole("link", { name: "#7" });
    expect(screen.queryByRole("button", { name: "Review queue" })).toBeNull();
    expect(new URL(String(callsTo(fetchMock, "/api/change-requests")[0]![0])).searchParams.get("scope")).toBe("mine");
  });
});

describe("notifications (ADR-039, ADR-040)", () => {
  const counts = (review: number | null, hod = 0) => () => ({
    body: {
      hodQueue: { pending: hod, oldestSubmittedAt: hod ? "2026-12-21T08:00:00Z" : null },
      reviewQueue: review === null ? null : { pending: review, oldestSubmittedAt: review ? "2026-12-20T08:00:00Z" : null },
    },
  });

  it("tells a reviewer on the start page and in the navigation how many requests wait for review", async () => {
    mockApi({ "/api/notifications": counts(3) }, { user: reviewer });
    const { location } = renderApp("/");
    const banner = (await screen.findByText(/waiting for your review/)).closest("[role=status]") as HTMLElement;
    expect(banner).toHaveTextContent("3 change requests are waiting for your review · oldest submitted");
    expect(screen.getByLabelText("3 change requests waiting for your approval")).toHaveTextContent("3");
    await userEvent.click(within(banner).getByRole("link", { name: "Open review queue" }));
    await waitFor(() => expect(location.current).toBe("/requests?scope=review"));
  });

  it("tells a head of department of any role what waits for them, and opens My approvals", async () => {
    mockApi({ "/api/notifications": counts(null, 2), "/api/change-requests": () => ({ body: { items: [], total: 0, page: 1, pageSize: 20 } }) });
    const { location } = renderApp("/");
    const banner = (await screen.findByText(/as head of department/)).closest("[role=status]") as HTMLElement;
    expect(banner).toHaveTextContent("2 change requests are waiting for your approval as head of department");
    expect(screen.getByLabelText("2 change requests waiting for your approval")).toHaveTextContent("2");
    await userEvent.click(within(banner).getByRole("link", { name: "Open my approvals" }));
    await waitFor(() => expect(location.current).toBe("/requests?scope=hod"));
    expect(await screen.findByRole("button", { name: "My approvals" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Review queue" })).toBeNull();      // a Business User
  });

  it("adds both queues in the badge for a reviewer who is also a head of department", async () => {
    mockApi({ "/api/notifications": counts(3, 2) }, { user: reviewer });
    renderApp("/");
    expect(await screen.findByLabelText("5 change requests waiting for your approval")).toHaveTextContent("5");
    expect(screen.getAllByRole("status").filter((e) => /waiting for your/.test(e.textContent ?? ""))).toHaveLength(2);
  });

  it("shows nothing when nothing is waiting", async () => {
    const fetchMock = mockApi({ "/api/notifications": counts(null) });
    renderApp("/");
    await waitFor(() => expect(callsTo(fetchMock, "/api/notifications")).toHaveLength(1));
    expect(await screen.findByRole("heading", { name: "Find data you can trust" })).toBeInTheDocument();
    expect(screen.queryByText(/waiting for your/)).toBeNull();
    expect(screen.queryByLabelText(/waiting for your approval/)).toBeNull();
  });

  it("re-reads the count after an approval, so the badge goes down at once", async () => {
    let count = 1;
    const fetchMock = mockApi({
      "/api/notifications": () => counts(count)(),
      "/api/change-requests/7/approve": () => { count = 0; return { body: { ...pending, status: "APPROVED", version: 3, allowedActions: [] } }; },
      "/api/change-requests/7": () => ({ body: pending }),
    }, { user: reviewer });
    renderApp("/requests/7");
    expect(await screen.findByLabelText("1 change request waiting for your approval")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(screen.queryByLabelText(/waiting for your approval/)).toBeNull());
    expect(callsTo(fetchMock, "/api/notifications").length).toBeGreaterThanOrEqual(2);
  });
});

describe("decision notifications (ADR-042)", () => {
  const queues = { hodQueue: { pending: 0, oldestSubmittedAt: null }, reviewQueue: null };
  const decided: DecisionItem[] = [
    { requestId: 12, objectType: "COLUMN", fullName: "ecommerce_dev.sales.customer_order.order_id", outcome: "REJECTED",
      stage: "HOD", decidedAt: "2026-12-23T10:00:00.123456Z" },
    { requestId: 9, objectType: "TABLE", fullName: "ecommerce_dev.sales.customer_order", outcome: "APPROVED",
      stage: "GOVERNANCE", decidedAt: "2026-12-22T15:30:00.000001Z" },
  ];

  it("lists decisions on my requests on the start page and dismisses them up to the newest one shown", async () => {
    let decisions: Decisions = { unseen: 2, latestDecidedAt: decided[0]!.decidedAt, items: decided };
    const fetchMock = mockApi({
      "/api/notifications": () => ({ body: { ...queues, decisions } }),
      "/api/notifications/decisions/seen": () => {
        decisions = { unseen: 0, latestDecidedAt: null, items: [] };
        return { body: decisions };
      },
    });
    renderApp("/");
    const banner = await screen.findByRole("region", { name: "Decisions on your change requests" });
    expect(banner).toHaveTextContent("2 of your change requests were decided");
    const lines = within(banner).getAllByRole("listitem");
    expect(lines[0]).toHaveTextContent(/Rejected\s*Request #12.*by your head of department/);
    expect(lines[1]).toHaveTextContent(/Approved\s*Request #9.*by Data Governance/);
    expect(within(banner).getByRole("link", { name: "Request #12" })).toHaveAttribute("href", "/requests/12");
    expect(screen.queryByLabelText(/waiting for your approval/)).toBeNull();          // the badge counts only queues

    await userEvent.click(within(banner).getByRole("button", { name: "Dismiss" }));
    await waitFor(() => expect(screen.queryByRole("region", { name: "Decisions on your change requests" })).toBeNull());
    const [[, init]] = callsTo(fetchMock, "/api/notifications/decisions/seen") as [[unknown, RequestInit]];
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ upTo: "2026-12-23T10:00:00.123456Z" });   // exactly as received
  });

  it("points to My requests when there are more decisions than shown", async () => {
    mockApi({ "/api/notifications": () => ({ body: { ...queues,
      decisions: { unseen: 7, latestDecidedAt: decided[0]!.decidedAt, items: decided } } }) });
    renderApp("/");
    const banner = await screen.findByRole("region", { name: "Decisions on your change requests" });
    expect(banner).toHaveTextContent("and 5 more");
    expect(within(banner).getByRole("link", { name: "see My requests" })).toHaveAttribute("href", "/requests?scope=mine");
  });

  it("shows nothing when every decision has been dismissed", async () => {
    const fetchMock = mockApi({ "/api/notifications": () => ({ body: { ...queues,
      decisions: { unseen: 0, latestDecidedAt: null, items: [] } } }) });
    renderApp("/");
    await waitFor(() => expect(callsTo(fetchMock, "/api/notifications")).toHaveLength(1));
    expect(await screen.findByRole("heading", { name: "Find data you can trust" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Decisions on your change requests" })).toBeNull();
  });
});

describe("approval stages (ADR-040)", () => {
  it("shows who approves at each stage and how the head of department was found", async () => {
    mockApi({ "/api/change-requests/7": () => ({ body: pending }) }, { user: reviewer });
    renderApp("/requests/7");
    const stages = await screen.findByRole("region", { name: "Approval stages" });
    expect(stages).toHaveTextContent("1 · Head of department");
    expect(stages).toHaveTextContent("shawn.mckay");
    expect(stages).toHaveTextContent("the requester's head of department (HR hierarchy)");
    expect(stages).toHaveTextContent("Approved");
    expect(stages).toHaveTextContent("“OK for Supply Chain.”");
    expect(stages).toHaveTextContent("E-mail sent");
    expect(stages).toHaveTextContent("2 · Data Governance");
    expect(stages).toHaveTextContent("Waiting");
  });

  it("lets the head of department approve at the first stage", async () => {
    const atHod: ChangeRequest = { ...pending, status: "PENDING_HOD_APPROVAL",
                                   hod: { ...pending.hod, approvedAt: null, comment: null, email: { status: "PENDING", sentAt: null } },
                                   history: pending.history.slice(0, 1) };
    const fetchMock = mockApi({
      "/api/change-requests/7/approve": () => ({ body: { ...atHod, status: "PENDING_APPROVAL", version: 3, allowedActions: [],
                                                         hod: { ...atHod.hod, approvedAt: "2026-12-23T08:00:00Z" } } }),
      "/api/change-requests/7": () => ({ body: atHod }),
    });
    renderApp("/requests/7");
    expect(await screen.findByText("Pending HOD approval")).toBeInTheDocument();
    expect(screen.getByText("E-mail queued")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByText("Pending governance approval")).toBeInTheDocument();
    expect(callsTo(fetchMock, "/api/change-requests/7/approve")).toHaveLength(1);
  });

  it("says when the head-of-department stage was skipped at the top of the organisation", async () => {
    const top: ChangeRequest = { ...pending, hod: { username: null, routing: "TOP_OF_ORGANISATION", approvedAt: null, comment: null, email: null } };
    mockApi({ "/api/change-requests/7": () => ({ body: top }) }, { user: reviewer });
    renderApp("/requests/7");
    const stages = await screen.findByRole("region", { name: "Approval stages" });
    expect(stages).toHaveTextContent("not needed: the requester is at the top of the organisation");
    expect(stages).toHaveTextContent("Skipped");
  });
});
