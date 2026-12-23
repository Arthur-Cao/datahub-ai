/** The workflow state machine as a pure function: every action from every state, for each kind of actor. */
import { describe, expect, it } from "vitest";
import { ACTIONS, allowedActions, decide, REQUEST_STATUSES, RULES } from "../src/workflow/stateMachine.js";

const requester = { userId: "U003", role: "BUSINESS_USER" as const };
const hod = { userId: "U049", role: "BUSINESS_USER" as const };          // the requester's head of department
const reviewer = { userId: "U010", role: "DATA_GOVERNANCE_OFFICER" as const };
const admin = { userId: "U011", role: "ADMINISTRATOR" as const };

describe("state machine", () => {
  it.each(ACTIONS.flatMap((a) => REQUEST_STATUSES.filter((s) => s !== "PENDING_HOD_APPROVAL").map((s) => [a, s] as const)))(
    "%s from %s", (action, status) => {
      const actor = RULES[action].by === "requester" ? requester : reviewer;
      const d = decide(action, { status, requesterId: "U003" }, actor);
      if (RULES[action].from.includes(status)) expect(d).toMatchObject({ ok: true, to: RULES[action].to });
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

describe("head-of-department stage (ADR-040)", () => {
  const atHod = { status: "PENDING_HOD_APPROVAL" as const, requesterId: "U003", hodUserId: hod.userId, hodApprovedAt: null };

  it("lets only the assigned HOD decide, whatever their role", () => {
    expect(decide("approve", atHod, hod)).toEqual({ ok: true, to: "PENDING_APPROVAL", stage: "HOD" });
    expect(decide("reject", atHod, hod)).toEqual({ ok: true, to: "REJECTED", stage: "HOD" });
    for (const other of [reviewer, admin, requester]) {
      expect(decide("approve", atHod, other)).toMatchObject({ ok: false, status: 403, code: "NOT_HOD" });
    }
    expect(allowedActions(atHod, hod)).toEqual(["approve", "reject"]);
    expect(allowedActions(atHod, reviewer)).toEqual([]);
    expect(allowedActions(atHod, requester)).toEqual(["withdraw"]);
  });

  it("needs a different officer for the final approval than the HOD who approved", () => {
    const officerAsHod = { userId: "U034", role: "DATA_GOVERNANCE_OFFICER" as const };
    const afterHod = { status: "PENDING_APPROVAL" as const, requesterId: "U026", hodUserId: officerAsHod.userId,
                       hodApprovedAt: "2026-12-23T08:00:00Z" };
    expect(decide("approve", afterHod, officerAsHod)).toMatchObject({ ok: false, status: 403, code: "SAME_APPROVER" });
    expect(decide("approve", afterHod, reviewer)).toEqual({ ok: true, to: "APPROVED", stage: "GOVERNANCE" });
    expect(decide("approve", afterHod, hod)).toMatchObject({ ok: false, status: 403, code: "FORBIDDEN" });   // not its HOD
    const businessHod = { ...afterHod, hodUserId: hod.userId };
    expect(decide("approve", businessHod, hod)).toMatchObject({ ok: false, status: 409, code: "INVALID_STATE" });
  });

  it("lets the requester withdraw at either stage", () => {
    expect(decide("withdraw", atHod, requester)).toEqual({ ok: true, to: "WITHDRAWN" });
  });
});
