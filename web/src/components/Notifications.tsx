import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../api/client";
import type { QueueCount } from "../api/types";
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
  return { hod: query.data?.hodQueue ?? null, review: query.data?.reviewQueue ?? null };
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
