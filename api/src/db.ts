import pg from "pg";
import type { Config } from "./config.js";

/** The subset of `pg.Pool` the queries use; lets tests substitute a failing pool. */
export interface Queryable {
  query<R extends pg.QueryResultRow = pg.QueryResultRow>(text: string, values?: unknown[]): Promise<pg.QueryResult<R>>;
}

export function createPool(db: Config["db"], options: { pgOptions?: string } = {}): pg.Pool {
  return new pg.Pool({
    ...db,
    max: 10,
    application_name: "datahub_api",
    connectionTimeoutMillis: 5_000,
    statement_timeout: 5_000,          // a runaway query cannot hold a connection forever
    idleTimeoutMillis: 30_000,
    ...(options.pgOptions ? { options: options.pgOptions } : {}),
  });
}
