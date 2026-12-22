import { NavLink, Outlet } from "react-router";

const link = ({ isActive }: { isActive: boolean }) =>
  `rounded-md px-3 py-2 text-sm font-medium ${isActive ? "bg-slate-900 text-white" : "text-slate-700 hover:bg-slate-200"}`;

export function Layout() {
  return (
    <div className="flex min-h-screen flex-col">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-6 py-3">
          <NavLink to="/" className="text-lg font-semibold tracking-tight">
            DataHub <span className="text-indigo-600">AI</span>
          </NavLink>
          <nav className="flex gap-1">
            <NavLink to="/" end className={link}>Catalog</NavLink>
            <NavLink to="/overview" className={link}>Overview</NavLink>
          </nav>
        </div>
      </header>
      <main className="mx-auto w-full max-w-7xl flex-1 px-6 py-6">
        <Outlet />
      </main>
      <footer className="border-t border-slate-200 bg-white">
        <p className="mx-auto max-w-7xl px-6 py-3 text-xs text-slate-500">
          Read-only catalog · source: <strong>simulated</strong> Unity Catalog · all data is synthetic ·
          viewing as Business User (sign-in arrives in Phase 5)
        </p>
      </footer>
    </div>
  );
}
