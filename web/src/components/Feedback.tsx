import { ApiError } from "../api/client";

export function Loading({ label = "Loading…" }: { label?: string }) {
  return <p className="py-8 text-center text-sm text-slate-500" role="status">{label}</p>;
}

export function ErrorMessage({ error }: { error: unknown }) {
  const message = error instanceof ApiError
    ? error.message
    : "The catalog service is not reachable. Is the API running (npm run dev:api)?";
  return (
    <div className="rounded-md border border-red-200 bg-red-50 p-4 text-sm text-red-800" role="alert">
      {message}
    </div>
  );
}

/** Shown wherever a RESTRICTED column definition is withheld (ADR-009/024). */
export function RestrictedNote() {
  return (
    <span className="text-sm italic text-slate-500" title="Visible to Data Engineers, Data Governance Officers and Administrators">
      Restricted — definition hidden for your role
    </span>
  );
}
