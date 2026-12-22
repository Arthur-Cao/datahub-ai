/**
 * Refresh the `catalog_search` view after approvals, outside the approval transaction (ADR-029).
 *
 * A refresh takes ~2.5-2.9 s at 50,000 objects (measured), so running it inside the approval transaction would hold
 * the request and definition locks that long and serialise approvals. Instead the approval commits first and asks for
 * a refresh here. Single flight: while one refresh runs, further requests are merged into one follow-up refresh.
 * Search and table detail therefore show an approved change after the refresh finishes (instant on the demo data).
 */
import type { Queryable } from "../db.js";

export class SearchRefresher {
  private running: Promise<void> | null = null;
  private again = false;

  constructor(private readonly db: Queryable, private readonly log: (msg: string, err?: unknown) => void) {}

  /** Ask for a refresh; returns immediately. */
  request(): void {
    if (this.running) {
      this.again = true;
      return;
    }
    this.running = this.loop().finally(() => {
      this.running = null;
    });
  }

  /** Resolves when no refresh is running or queued (tests, graceful shutdown). */
  async idle(): Promise<void> {
    while (this.running) await this.running;
  }

  private async loop(): Promise<void> {
    do {
      this.again = false;
      try {
        await this.db.query("SELECT refresh_catalog_search()");
      } catch (e) {
        this.log("search view refresh failed (the next approval or sync retries it)", e);
      }
    } while (this.again);
  }
}
