/**
 * The change-request state machine (ADR-029) as pure functions: who may do what, from which state.
 *
 *   DRAFT --submit--> PENDING_APPROVAL --approve--> APPROVED --(publish job, ADR-030)--> PUBLISHED
 *     |  \--edit--> DRAFT          |   \--reject--> REJECTED      ^                \--> PUBLISH_FAILED
 *     \-------withdraw-------------+--> WITHDRAWN                 \------(retry by DGO/Admin)----/
 * The publish transitions are made by the Python batch job and the publish-job retry, not by these user actions.
 * PUBLISHING exists in the schema but is unused: a job is "in progress" while its row is locked (ADR-030).
 *
 * Permission errors (403) are checked before state errors (409), so a user without the right never learns more.
 */
import { can, type AuthUser } from "../viewer.js";

export const REQUEST_STATUSES = ["DRAFT", "PENDING_APPROVAL", "APPROVED", "REJECTED", "WITHDRAWN",
                                 "PUBLISHING", "PUBLISHED", "PUBLISH_FAILED"] as const;
export type RequestStatus = (typeof REQUEST_STATUSES)[number];

export const ACTIONS = ["edit", "submit", "withdraw", "approve", "reject"] as const;
export type Action = (typeof ACTIONS)[number];

interface Rule { from: readonly RequestStatus[]; to: RequestStatus; by: "requester" | "reviewer" }

export const RULES: Record<Action, Rule> = {
  edit:     { from: ["DRAFT"], to: "DRAFT", by: "requester" },
  submit:   { from: ["DRAFT"], to: "PENDING_APPROVAL", by: "requester" },
  withdraw: { from: ["DRAFT", "PENDING_APPROVAL"], to: "WITHDRAWN", by: "requester" },
  approve:  { from: ["PENDING_APPROVAL"], to: "APPROVED", by: "reviewer" },
  reject:   { from: ["PENDING_APPROVAL"], to: "REJECTED", by: "reviewer" },
};

export type Decision =
  | { ok: true; to: RequestStatus }
  | { ok: false; status: 403 | 409; code: string; message: string };

export function decide(action: Action, request: { status: RequestStatus; requesterId: string },
                       actor: Pick<AuthUser, "userId" | "role">): Decision {
  const rule = RULES[action];
  if (rule.by === "requester" && actor.userId !== request.requesterId) {
    return { ok: false, status: 403, code: "NOT_REQUESTER", message: "only the requester can do this" };
  }
  if (rule.by === "reviewer") {
    if (!can(actor.role, "change-request:review")) {
      return { ok: false, status: 403, code: "FORBIDDEN", message: "only a Data Governance Officer can review requests" };
    }
    if (actor.userId === request.requesterId) {
      return { ok: false, status: 403, code: "SELF_REVIEW", message: "you cannot review your own request" };
    }
  }
  if (!rule.from.includes(request.status)) {
    return { ok: false, status: 409, code: "INVALID_STATE", message: `cannot ${action} a request that is ${request.status}` };
  }
  return { ok: true, to: rule.to };
}

/** The actions the UI may offer this user for this request. */
export function allowedActions(request: { status: RequestStatus; requesterId: string },
                               actor: Pick<AuthUser, "userId" | "role">): Action[] {
  return ACTIONS.filter((a) => decide(a, request, actor).ok);
}
