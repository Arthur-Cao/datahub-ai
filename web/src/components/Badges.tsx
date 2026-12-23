import type { RequestStatus, Sensitivity, SyncStatus } from "../api/types";

const REQUEST: Record<RequestStatus, { label: string; className: string }> = {
  DRAFT: { label: "Draft", className: "bg-slate-100 text-slate-700 ring-slate-300" },
  PENDING_HOD_APPROVAL: { label: "Pending HOD approval", className: "bg-amber-100 text-amber-900 ring-amber-200" },
  PENDING_APPROVAL: { label: "Pending governance approval", className: "bg-sky-100 text-sky-800 ring-sky-200" },
  APPROVED: { label: "Approved", className: "bg-emerald-100 text-emerald-800 ring-emerald-200" },
  REJECTED: { label: "Rejected", className: "bg-rose-100 text-rose-800 ring-rose-200" },
  WITHDRAWN: { label: "Withdrawn", className: "bg-slate-200 text-slate-600 ring-slate-300" },
  PUBLISHING: { label: "Publishing", className: "bg-brand-100 text-brand-800 ring-brand-200" },
  PUBLISHED: { label: "Published", className: "bg-emerald-600 text-white ring-emerald-700" },
  PUBLISH_FAILED: { label: "Publish failed", className: "bg-red-100 text-red-800 ring-red-200" },
};

export function RequestStatusBadge({ status }: { status: RequestStatus }) {
  const s = REQUEST[status];
  return <span className={`${base} ${s.className}`}>{s.label}</span>;
}

const STATUS: Record<SyncStatus, { label: string; className: string; help: string }> = {
  IN_SYNC: { label: "In sync", className: "bg-emerald-100 text-emerald-800 ring-emerald-200",
             help: "The Unity Catalog comment equals the approved definition." },
  PENDING_PUBLISH: { label: "Pending publish", className: "bg-brand-100 text-brand-800 ring-brand-200",
                     help: "A newly approved definition is queued for publishing to Unity Catalog." },
  NOT_PUBLISHED: { label: "Not published", className: "bg-sky-100 text-sky-800 ring-sky-200",
                   help: "An approved definition exists but Unity Catalog has no comment yet." },
  DRIFTED: { label: "Drifted", className: "bg-amber-100 text-amber-900 ring-amber-200",
             help: "The Unity Catalog comment differs from the approved definition." },
  UNDOCUMENTED: { label: "Undocumented", className: "bg-rose-100 text-rose-800 ring-rose-200",
                  help: "The object exists in Unity Catalog but has no approved definition." },
  ORPHANED: { label: "Orphaned", className: "bg-slate-200 text-slate-700 ring-slate-300",
              help: "An approved definition exists but the object is no longer in Unity Catalog." },
};

const SENSITIVITY: Record<Sensitivity, string> = {
  PUBLIC: "bg-white text-slate-700 ring-slate-300",
  INTERNAL: "bg-slate-100 text-slate-800 ring-slate-300",
  CONFIDENTIAL: "bg-violet-100 text-violet-800 ring-violet-200",
  RESTRICTED: "bg-red-100 text-red-800 ring-red-200",
};

const base = "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset whitespace-nowrap";

export function StatusBadge({ status }: { status: SyncStatus }) {
  const s = STATUS[status];
  return <span className={`${base} ${s.className}`} title={s.help}>{s.label}</span>;
}

export function statusHelp(status: SyncStatus): string {
  return STATUS[status].help;
}

export function statusLabel(status: SyncStatus): string {
  return STATUS[status].label;
}

export function SensitivityBadge({ sensitivity }: { sensitivity: Sensitivity | null }) {
  if (!sensitivity) return <span className="text-xs text-slate-400">—</span>;
  return <span className={`${base} ${SENSITIVITY[sensitivity]}`}>{sensitivity}</span>;
}
