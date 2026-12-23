import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../api/client";
import { useCan } from "../auth";
import { formatDateTime } from "../hooks";

export const NOTIFICATIONS_KEY = ["notifications"] as const;
/** How often the review queue count is re-read while the app is open (ADR-039: polling, no push channel). */
export const NOTIFICATIONS_POLL_MS = 60_000;
const REVIEW_QUEUE = "/requests?scope=review";

/**
 * Requests waiting for the signed-in Data Governance Officer, excluding their own. Only reviewers ask: other roles
 * would always get null. Re-read every minute, when the window regains focus and after an approval or rejection.
 */
export function useReviewQueue() {
  const canReview = useCan("change-request:review");
  const query = useQuery({
    queryKey: NOTIFICATIONS_KEY,
    queryFn: api.notifications,
    enabled: canReview,
    staleTime: 0,
    refetchInterval: NOTIFICATIONS_POLL_MS,
    refetchOnWindowFocus: true,
  });
  return canReview ? query.data?.reviewQueue ?? null : null;
}

const plural = (n: number) => `${n} change request${n === 1 ? "" : "s"}`;

/** Count next to "Requests" in the navigation; nothing when the queue is empty. */
export function ReviewQueueBadge() {
  const queue = useReviewQueue();
  if (!queue || queue.pending === 0) return null;
  return (
    <span aria-label={`${plural(queue.pending)} waiting for your review`}
          className="ml-1.5 rounded-full bg-amber-500 px-1.5 py-0.5 text-xs font-semibold text-white">
      {queue.pending > 99 ? "99+" : queue.pending}
    </span>
  );
}

/** Shown on the start page after sign-in; nothing when the queue is empty. */
export function ReviewQueueBanner() {
  const queue = useReviewQueue();
  if (!queue || queue.pending === 0) return null;
  return (
    <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm">
      <p className="text-amber-900">
        <strong>{plural(queue.pending)}</strong> {queue.pending === 1 ? "is" : "are"} waiting for your review
        {queue.oldestSubmittedAt && <> · oldest submitted {formatDateTime(queue.oldestSubmittedAt)}</>}
      </p>
      <Link to={REVIEW_QUEUE} className="rounded-full bg-amber-600 px-4 py-1.5 font-bold text-white hover:bg-amber-700">
        Open review queue
      </Link>
    </div>
  );
}
