import { useMutation, useQueryClient } from "@tanstack/react-query";
import { NavLink, Outlet, useNavigate } from "react-router";
import { api } from "../api/client";
import { ME_KEY, ROLE_LABELS, useCan, useMe } from "../auth";
import { ReviewQueueBadge } from "./Notifications";

// Second navigation row: bold teal links; the current page is underlined in the brand colour.
const link = ({ isActive }: { isActive: boolean }) =>
  `-mb-px flex items-center border-b-4 px-1 py-3 text-[15px] font-bold ${
    isActive ? "border-brand-700 text-brand-900" : "border-transparent text-brand-700 hover:border-brand-200 hover:text-brand-900"}`;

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
    <div className="flex h-full items-stretch text-sm text-white">
      <span className="flex flex-col justify-center border-l border-white/20 px-5 text-right leading-tight">
        <span className="block font-bold">{user.username}</span>
        <span className="block text-xs text-brand-100">{ROLE_LABELS[user.role]} · {user.department}</span>
      </span>
      <button type="button" onClick={() => logout.mutate()} disabled={logout.isPending}
              className="border-l border-white/20 px-5 font-bold hover:bg-brand-800 disabled:opacity-60">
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
      <header>
        <div className="bg-brand-700">
          <div className="mx-auto flex h-16 max-w-7xl items-stretch justify-between gap-6 px-6">
            <NavLink to="/" className="flex items-center gap-3 text-white">
              <span aria-hidden="true"
                    className="grid h-9 w-9 place-items-center rounded-full border-2 border-white/80 text-sm font-extrabold">DH</span>
              <span className="text-xl font-extrabold tracking-tight">DataHub <span className="text-accent-400">AI</span></span>
            </NavLink>
            <UserMenu />
          </div>
        </div>
        <div aria-hidden="true" className="h-1.5 bg-accent-500" />
        <div className="border-b border-slate-200 bg-white">
          <nav aria-label="Main" className="mx-auto flex max-w-7xl gap-8 px-6">
            <NavLink to="/" end className={link}>Catalog</NavLink>
            <NavLink to="/overview" className={link}>Overview</NavLink>
            <NavLink to="/requests" className={link}>Requests<ReviewQueueBadge /></NavLink>
            <NavLink to="/assistant" className={link}>Assistant</NavLink>
            {canSeePublishing && <NavLink to="/publishing" className={link}>Publishing</NavLink>}
          </nav>
        </div>
      </header>
      <main className="mx-auto w-full max-w-7xl flex-1 px-6 py-6">
        <Outlet />
      </main>
      <footer className="bg-brand-800">
        <p className="mx-auto max-w-7xl px-6 py-3 text-xs text-brand-100">
          Source: <strong>simulated</strong> Unity Catalog · all data is synthetic
          {user && <> · signed in as {ROLE_LABELS[user.role]}{user.canSeeRestricted ? " (can see restricted definitions)" : ""}</>}
        </p>
      </footer>
    </div>
  );
}
