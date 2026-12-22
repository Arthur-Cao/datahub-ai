/**
 * Who is asking, and what they may do (ADR-009, ADR-024, ADR-028).
 *
 * The viewer is derived from the authenticated session on the server (see auth/middleware.ts); nothing the client
 * sends -- no header, parameter or body field -- can change it. Catalog queries take a `Viewer` and apply the
 * RESTRICTED-column rule in SQL.
 */
export const ROLES = ["BUSINESS_USER", "DATA_ENGINEER", "DATA_GOVERNANCE_OFFICER", "ADMINISTRATOR"] as const;
export type Role = (typeof ROLES)[number];

/** The signed-in person, as loaded from `users` via their session. */
export interface AuthUser {
  userId: string;
  username: string;
  department: string;
  role: Role;
}

export interface Viewer {
  role: Role;
  /** May read definitions (and UC comments) of RESTRICTED columns. */
  canSeeRestricted: boolean;
}

/**
 * Role-based permissions (ADR-028). One role per user. Separation of duties: approving is reserved to Data
 * Governance Officers -- not Administrators -- and nobody may approve their own request (enforced in Phase 5b).
 */
export const PERMISSIONS = {
  "metadata:read-restricted": ["DATA_ENGINEER", "DATA_GOVERNANCE_OFFICER", "ADMINISTRATOR"],
  "change-request:create": ["BUSINESS_USER", "DATA_ENGINEER", "DATA_GOVERNANCE_OFFICER", "ADMINISTRATOR"],
  "change-request:review": ["DATA_GOVERNANCE_OFFICER"],
  "publish:retry": ["DATA_GOVERNANCE_OFFICER", "ADMINISTRATOR"],
  "audit:read": ["DATA_GOVERNANCE_OFFICER", "ADMINISTRATOR"],
} as const satisfies Record<string, readonly Role[]>;
export type Permission = keyof typeof PERMISSIONS;

export function can(role: Role, permission: Permission): boolean {
  return (PERMISSIONS[permission] as readonly Role[]).includes(role);
}

export function permissionsOf(role: Role): Permission[] {
  return (Object.keys(PERMISSIONS) as Permission[]).filter((p) => can(role, p));
}

export function viewerFor(role: Role): Viewer {
  return { role, canSeeRestricted: can(role, "metadata:read-restricted") };
}
