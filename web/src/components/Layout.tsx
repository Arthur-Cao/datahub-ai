import { useMutation, useQueryClient } from "@tanstack/react-query";
import { NavLink, Outlet, useNavigate } from "react-router";
import { api } from "../api/client";
import { ME_KEY, ROLE_LABELS, useCan, useMe } from "../auth";
import { ReviewQueueBadge } from "./Notifications";

const link = ({ isActive }: { isActive: boolean }) =>
  `rounded-md px-3 py-2 text-sm font-medium ${isActive ? "bg-slate-900 text-white" : "text-slate-700 hover:bg-slate-200"}`;

function UserMenu() {
  const { data: user } = useMe();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const logout = useMutation({
    mutationFn: api.logout,
    onSettled: () => {
      queryClient.clear();                     // drop everything cached for this user
      queryClient.setQueryData(ME_KEY, null);
      navigate("/login", { replace: true });
    },
  });
  if (!user) return null;
  return (
    <div className="flex items-center gap-3 text-sm">
      <span className="text-right leading-tight">
        <span className="block font-medium text-slate-900">{user.username}</span>
        <span className="block text-xs text-slate-500">{ROLE_LABELS[user.role]} · {user.department}</span>
      </span>
      <button type="button" onClick={() => logout.mutate()} disabled={logout.isPending}
              className="rounded-md border border-slate-300 px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-100">
        Sign out
      </button>
    </div>
  );
}

export function Layout() {
  const { data: user } = useMe();
  const canSeePublishing = useCan("audit:read");
  return (
    <div className="flex min-h-screen flex-col">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-6 px-6 py-3">
          <div className="flex items-center gap-6">
            <NavLink to="/" className="text-lg font-semibold tracking-tight">
              DataHub <span className="text-indigo-600">AI</span>
            </NavLink>
            <nav className="flex gap-1">
              <NavLink to="/" end className={link}>Catalog</NavLink>
              <NavLink to="/overview" className={link}>Overview</NavLink>
              <NavLink to="/requests" className={link}>Requests<ReviewQueueBadge /></NavLink>
              <NavLink to="/assistant" className={link}>Assistant</NavLink>
              {canSeePublishing && <NavLink to="/publishing" className={link}>Publishing</NavLink>}
            </nav>
          </div>
          <UserMenu />
        </div>
      </header>
      <main className="mx-auto w-full max-w-7xl flex-1 px-6 py-6">
        <Outlet />
      </main>
      <footer className="border-t border-slate-200 bg-white">
        <p className="mx-auto max-w-7xl px-6 py-3 text-xs text-slate-500">
          Source: <strong>simulated</strong> Unity Catalog · all data is synthetic
          {user && <> · signed in as {ROLE_LABELS[user.role]}{user.canSeeRestricted ? " (can see restricted definitions)" : ""}</>}
        </p>
      </footer>
    </div>
  );
}
