/**
 * The change-request state machine (ADR-029, two stages since ADR-040) as pure functions: who may do what, from
 * which state.
 *
 *   DRAFT --submit--> PENDING_HOD_APPROVAL --approve (HOD)--> PENDING_APPROVAL --approve (DGO)--> APPROVED --> PUBLISHED
 *     |  \--edit--> DRAFT      |   \--reject (HOD)--> REJECTED     |   \--reject (DGO)--> REJECTED      \--> PUBLISH_FAILED
 *     \-------withdraw---------+-------------------------------------+--> WITHDRAWN
 * Submit goes straight to PENDING_APPROVAL when the requester is at the top of the organisation (no HOD above them):
 * the service decides that from the HR hierarchy. The publish transitions are made by the Python batch job and the
 * publish-job retry, not by these user actions. PUBLISHING exists in the schema but is unused (ADR-030).
 *
 * Who approves at each stage:
 *   PENDING_HOD_APPROVAL -- only the head of department stored on the request (any role: the right comes from HR);
 *   PENDING_APPROVAL     -- a Data Governance Officer who is neither the requester nor the HOD who approved it.
 * Permission errors (403) are checked before state errors (409), so a user without the right never learns more.
 */
import { can, type AuthUser } from "../viewer.js";

export const REQUEST_STATUSES = ["DRAFT", "PENDING_HOD_APPROVAL", "PENDING_APPROVAL", "APPROVED", "REJECTED",
                                 "WITHDRAWN", "PUBLISHING", "PUBLISHED", "PUBLISH_FAILED"] as const;
export type RequestStatus = (typeof REQUEST_STATUSES)[number];
export const PENDING_STATUSES: readonly RequestStatus[] = ["PENDING_HOD_APPROVAL", "PENDING_APPROVAL"];

export const ACTIONS = ["edit", "submit", "withdraw", "approve", "reject"] as const;
export type Action = (typeof ACTIONS)[number];

interface Rule { from: readonly RequestStatus[]; to: RequestStatus; by: "requester" | "approver" }

/** Approve and reject list the governance stage; at the HOD stage see decideHod. */
export const RULES: Record<Action, Rule> = {
  edit:     { from: ["DRAFT"], to: "DRAFT", by: "requester" },
  submit:   { from: ["DRAFT"], to: "PENDING_HOD_APPROVAL", by: "requester" },
  withdraw: { from: ["DRAFT", "PENDING_HOD_APPROVAL", "PENDING_APPROVAL"], to: "WITHDRAWN", by: "requester" },
  approve:  { from: ["PENDING_APPROVAL"], to: "APPROVED", by: "approver" },
  reject:   { from: ["PENDING_APPROVAL"], to: "REJECTED", by: "approver" },
};

export interface RequestState {
  status: RequestStatus;
  requesterId: string;
  hodUserId?: string | null;          // the HOD assigned at submission (NULL: no HOD stage)
  hodApprovedAt?: Date | string | null;
}

export type Stage = "HOD" | "GOVERNANCE";

export type Decision =
  | { ok: true; to: RequestStatus; stage?: Stage }
  | { ok: false; status: 403 | 409; code: string; message: string };

const deny = (status: 403 | 409, code: string, message: string): Decision => ({ ok: false, status, code, message });

function decideHod(action: "approve" | "reject", request: RequestState, actor: Pick<AuthUser, "userId">): Decision {
  if (!request.hodUserId || actor.userId !== request.hodUserId) {
    return deny(403, "NOT_HOD", "only the requester's head of department can decide at this stage");
  }
  return { ok: true, to: action === "approve" ? "PENDING_APPROVAL" : "REJECTED", stage: "HOD" };
}

export function decide(action: Action, request: RequestState, actor: Pick<AuthUser, "userId" | "role">): Decision {
  const rule = RULES[action];
  if (rule.by === "requester" && actor.userId !== request.requesterId) {
    return deny(403, "NOT_REQUESTER", "only the requester can do this");
  }
  if (rule.by === "approver") {
    if (request.status === "PENDING_HOD_APPROVAL") return decideHod(action as "approve" | "reject", request, actor);
    if (!can(actor.role, "change-request:review")) {
      // The request's HOD may see it, so telling them it has moved on reveals nothing (e.g. a double click).
      if (request.hodUserId && actor.userId === request.hodUserId) {
        return deny(409, "INVALID_STATE", `cannot ${action} a request that is ${request.status}: the HOD stage is over`);
      }
      return deny(403, "FORBIDDEN", "only a Data Governance Officer can review requests");
    }
    if (actor.userId === request.requesterId) {
      return deny(403, "SELF_REVIEW", "you cannot review your own request");
    }
    if (request.hodApprovedAt && actor.userId === request.hodUserId) {
      return deny(403, "SAME_APPROVER", "you approved this request as head of department; another officer must give the final approval");
    }
  }
  if (!rule.from.includes(request.status)) {
    return deny(409, "INVALID_STATE", `cannot ${action} a request that is ${request.status}`);
  }
  return rule.by === "approver" ? { ok: true, to: rule.to, stage: "GOVERNANCE" } : { ok: true, to: rule.to };
}

/** The actions the UI may offer this user for this request. */
export function allowedActions(request: RequestState, actor: Pick<AuthUser, "userId" | "role">): Action[] {
  return ACTIONS.filter((a) => decide(a, request, actor).ok);
}
