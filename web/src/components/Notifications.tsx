import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../api/client";
import type { DecisionItem, Decisions, Notifications, QueueCount } from "../api/types";
import { formatDateTime } from "../hooks";

export const NOTIFICATIONS_KEY = ["notifications"] as const;
/** How often the queue counts are re-read while the app is open (ADR-039: polling, no push channel). */
export const NOTIFICATIONS_POLL_MS = 60_000;

/**
 * What waits for the signed-in user (ADR-039, ADR-040): requests to approve as head of department (any role -- the
 * right comes from the HR hierarchy) and, for Data Governance Officers, the governance review queue. Re-read every
 * minute, when the window regains focus and after an approval or rejection.
 */
export function useQueues() {
  const query = useQuery({
    queryKey: NOTIFICATIONS_KEY,
    queryFn: api.notifications,
    staleTime: 0,
    refetchInterval: NOTIFICATIONS_POLL_MS,
    refetchOnWindowFocus: true,
  });
  return { hod: query.data?.hodQueue ?? null, review: query.data?.reviewQueue ?? null,
           decisions: query.data?.decisions ?? null };
}

const plural = (n: number) => `${n} change request${n === 1 ? "" : "s"}`;
const waiting = (q: QueueCount | null) => (q && q.pending > 0 ? q : null);

/** Count next to "Requests" in the navigation (both queues together); nothing when nothing is waiting. */
export function ReviewQueueBadge() {
  const { hod, review } = useQueues();
  const total = (hod?.pending ?? 0) + (review?.pending ?? 0);
  if (total === 0) return null;
  return (
    <span aria-label={`${plural(total)} waiting for your approval`}
          className="ml-1.5 rounded-full bg-amber-500 px-1.5 py-0.5 text-xs font-semibold text-white">
      {total > 99 ? "99+" : total}
    </span>
  );
}

function QueueLine({ queue, text, to, action }: { queue: QueueCount; text: string; to: string; action: string }) {
  return (
    <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm">
      <p className="text-amber-900">
        <strong>{plural(queue.pending)}</strong> {queue.pending === 1 ? "is" : "are"} {text}
        {queue.oldestSubmittedAt && <> · oldest submitted {formatDateTime(queue.oldestSubmittedAt)}</>}
      </p>
      <Link to={to} className="rounded-full bg-amber-600 px-4 py-1.5 font-bold text-white hover:bg-amber-700">{action}</Link>
    </div>
  );
}

/** Shown on the start page after sign-in: one line per queue that has something waiting. */
export function ReviewQueueBanner() {
  const { hod, review } = useQueues();
  const h = waiting(hod);
  const r = waiting(review);
  if (!h && !r) return null;
  return (
    <div className="space-y-2">
      {h && <QueueLine queue={h} text="waiting for your approval as head of department" to="/requests?scope=hod"
                       action="Open my approvals" />}
      {r && <QueueLine queue={r} text="waiting for your review" to="/requests?scope=review" action="Open review queue" />}
    </div>
  );
}

const OUTCOME: Record<DecisionItem["outcome"], { label: string; className: string }> = {
  APPROVED: { label: "Approved", className: "bg-emerald-100 text-emerald-800" },
  REJECTED: { label: "Rejected", className: "bg-rose-100 text-rose-800" },
};
const BY: Record<DecisionItem["stage"], string> = { HOD: "by your head of department", GOVERNANCE: "by Data Governance" };

/**
 * Decisions on the signed-in user's own requests (ADR-042), on the start page: one line per decision (newest first,
 * at most five) linking to the request, where the reviewer's comment is shown. Dismiss moves the user's read cursor
 * to the newest decision displayed, so one that arrives meanwhile still appears.
 */
export function DecisionBanner() {
  const { decisions } = useQueues();
  const queryClient = useQueryClient();
  const dismiss = useMutation({
    mutationFn: (upTo: string) => api.decisionsSeen(upTo),
    onSuccess: (next: Decisions) => queryClient.setQueryData<Notifications>(NOTIFICATIONS_KEY,
      (old) => (old ? { ...old, decisions: next } : old)),
  });
  if (!decisions || decisions.unseen === 0 || !decisions.latestDecidedAt) return null;
  const upTo = decisions.latestDecidedAt;
  const more = decisions.unseen - decisions.items.length;
  return (
    <section aria-label="Decisions on your change requests" className="rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-semibold text-brand-900">
          {decisions.unseen === 1 ? "Your change request was decided" : `${decisions.unseen} of your change requests were decided`}
        </h2>
        <button type="button" onClick={() => dismiss.mutate(upTo)} disabled={dismiss.isPending}
                className="rounded-full border border-slate-300 px-3 py-1 text-slate-700 hover:bg-slate-50 disabled:opacity-50">
          Dismiss
        </button>
      </div>
      <ul className="mt-2 space-y-1.5">
        {decisions.items.map((d) => (
          <li key={d.requestId} className="flex flex-wrap items-center gap-2">
            <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${OUTCOME[d.outcome].className}`}>
              {OUTCOME[d.outcome].label}
            </span>
            <Link to={`/requests/${d.requestId}`} className="font-medium text-brand-700 hover:underline">
              Request #{d.requestId}
            </Link>
            <span className="break-all font-mono text-xs text-slate-600">{d.fullName}</span>
            <span className="text-slate-500">{BY[d.stage]} · {formatDateTime(d.decidedAt)}</span>
          </li>
        ))}
      </ul>
      {more > 0 && (
        <p className="mt-2 text-slate-600">
          and {more} more — <Link to="/requests?scope=mine" className="text-brand-700 hover:underline">see My requests</Link>
        </p>
      )}
      {dismiss.isError && <p role="alert" className="mt-2 text-rose-700">Could not dismiss: {dismiss.error.message}</p>}
    </section>
  );
}
