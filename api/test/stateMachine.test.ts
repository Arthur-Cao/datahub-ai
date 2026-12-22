/** The workflow state machine as a pure function: every action from every state, for each kind of actor. */
import { describe, expect, it } from "vitest";
import { ACTIONS, allowedActions, decide, REQUEST_STATUSES, RULES } from "../src/workflow/stateMachine.js";

const requester = { userId: "U003", role: "BUSINESS_USER" as const };
const reviewer = { userId: "U010", role: "DATA_GOVERNANCE_OFFICER" as const };
const admin = { userId: "U011", role: "ADMINISTRATOR" as const };

describe("state machine", () => {
  it.each(ACTIONS.flatMap((a) => REQUEST_STATUSES.map((s) => [a, s] as const)))("%s from %s", (action, status) => {
    const actor = RULES[action].by === "requester" ? requester : reviewer;
    const d = decide(action, { status, requesterId: "U003" }, actor);
    if (RULES[action].from.includes(status)) expect(d).toEqual({ ok: true, to: RULES[action].to });
    else expect(d).toMatchObject({ ok: false, status: 409, code: "INVALID_STATE" });
  });

  it("checks permissions before state, so outsiders learn nothing about the state", () => {
    expect(decide("approve", { status: "REJECTED", requesterId: "U003" }, admin))
      .toMatchObject({ ok: false, status: 403, code: "FORBIDDEN" });
    expect(decide("withdraw", { status: "APPROVED", requesterId: "U003" }, reviewer))
      .toMatchObject({ ok: false, status: 403, code: "NOT_REQUESTER" });
  });

  it("never lets a reviewer review their own request", () => {
    const own = { status: "PENDING_APPROVAL" as const, requesterId: reviewer.userId };
    expect(decide("approve", own, reviewer)).toMatchObject({ ok: false, code: "SELF_REVIEW" });
    expect(decide("reject", own, reviewer)).toMatchObject({ ok: false, code: "SELF_REVIEW" });
    expect(allowedActions(own, reviewer)).toEqual(["withdraw"]);
  });

  it("offers the right actions per state and actor", () => {
    const pending = { status: "PENDING_APPROVAL" as const, requesterId: "U003" };
    expect(allowedActions(pending, requester)).toEqual(["withdraw"]);
    expect(allowedActions(pending, reviewer)).toEqual(["approve", "reject"]);
    expect(allowedActions(pending, admin)).toEqual([]);
    expect(allowedActions({ status: "DRAFT", requesterId: "U003" }, requester)).toEqual(["edit", "submit", "withdraw"]);
    expect(allowedActions({ status: "PUBLISHED", requesterId: "U003" }, reviewer)).toEqual([]);
  });
});
