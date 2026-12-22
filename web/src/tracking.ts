/**
 * Behaviour tracking in the browser (Phase 6, ADR-031): fire-and-forget. A failed or slow tracking request never
 * shows an error, blocks rendering or retries. The API decides who the user is (session cookie) and drops
 * duplicates within 30 s; this module also skips an identical event sent in the last few seconds, which covers
 * React StrictMode running effects twice and quick re-renders without a request.
 */
import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { api } from "./api/client";
import type { ActivityEvent } from "./api/types";

export const CLIENT_DEDUPE_MS = 5_000;
export const RECENT_KEY = ["activity", "recent"] as const;

const lastSent = new Map<string, number>();

/** For tests: forget which events were sent. */
export function resetTracking(): void {
  lastSent.clear();
}

/** Send `event` unless the same one was sent moments ago. Resolves true if a request was sent and accepted. */
export async function track(event: ActivityEvent): Promise<boolean> {
  const key = JSON.stringify(event);
  const now = Date.now();
  if (now - (lastSent.get(key) ?? -Infinity) < CLIENT_DEDUPE_MS) return false;
  lastSent.set(key, now);
  try {
    await api.track(event);
    return true;
  } catch {
    return false;          // tracking must never break the page
  }
}

/** Track `event` once whenever it changes; `null` sends nothing. Refreshes "Recently viewed" after a view. */
export function useTrack(event: ActivityEvent | null): void {
  const client = useQueryClient();
  const key = event ? JSON.stringify(event) : null;
  useEffect(() => {
    if (!event) return;
    void track(event).then((sent) => {
      if (sent && event.actionType !== "SEARCH") void client.invalidateQueries({ queryKey: RECENT_KEY });
    });
  }, [key]);   // the serialised event, not the object identity
}
