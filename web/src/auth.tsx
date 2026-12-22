/**
 * Sign-in state in the UI. The server decides who the user is (session cookie); the UI only asks `/api/auth/me`.
 * Hiding something in the UI is a convenience, never a security control -- the API enforces every rule.
 */
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";
import { api } from "./api/client";
import type { Role } from "./api/types";
import { ErrorMessage, Loading } from "./components/Feedback";

export const ME_KEY = ["me"] as const;

export const ROLE_LABELS: Record<Role, string> = {
  BUSINESS_USER: "Business User",
  DATA_ENGINEER: "Data Engineer",
  DATA_GOVERNANCE_OFFICER: "Data Governance Officer",
  ADMINISTRATOR: "Administrator",
};

export function useMe() {
  return useQuery({ queryKey: ME_KEY, queryFn: api.me, staleTime: 5 * 60_000 });
}

/** Whether the signed-in user's role has a permission (for showing buttons only; the API decides). */
export function useCan(permission: string): boolean {
  return useMe().data?.permissions.includes(permission) ?? false;
}

/** Only an app-internal path is a valid return target (prevents open redirects via ?next=). */
export function safeNext(next: string | null): string {
  return next && next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/\\") ? next : "/";
}

export function RequireAuth({ children }: { children: ReactNode }) {
  const me = useMe();
  const location = useLocation();
  if (me.isPending) return <Loading />;
  if (me.isError) return <div className="mx-auto max-w-xl p-6"><ErrorMessage error={me.error} /></div>;
  if (!me.data) {
    const next = `${location.pathname}${location.search}${location.hash}`;
    return <Navigate to={next === "/" ? "/login" : `/login?next=${encodeURIComponent(next)}`} replace />;
  }
  return <>{children}</>;
}
