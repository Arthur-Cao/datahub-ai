/**
 * Who is asking, as far as metadata visibility is concerned (ADR-009, ADR-024).
 *
 * There is no authentication until Phase 5. The viewer is therefore fixed SERVER-SIDE to the least privileged role;
 * nothing the client sends can change it. Phase 5 replaces `resolveViewer` with one that reads the authenticated
 * session -- the queries already take a `Viewer`, so they do not change.
 */
import type { Request } from "express";

export type Role = "BUSINESS_USER" | "DATA_ENGINEER" | "DATA_GOVERNANCE_OFFICER" | "ADMINISTRATOR";

export interface Viewer {
  role: Role;
  /** May read definitions (and UC comments) of RESTRICTED columns. */
  canSeeRestricted: boolean;
}

const RESTRICTED_READERS: ReadonlySet<Role> = new Set(["DATA_ENGINEER", "DATA_GOVERNANCE_OFFICER", "ADMINISTRATOR"]);

export function viewerFor(role: Role): Viewer {
  return { role, canSeeRestricted: RESTRICTED_READERS.has(role) };
}

export type ViewerResolver = (req: Request) => Viewer;

/** Phase 4: every request is an anonymous Business User. */
export const anonymousBusinessUser: ViewerResolver = () => viewerFor("BUSINESS_USER");
