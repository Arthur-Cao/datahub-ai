import pg from "pg";
import type { Config } from "./config.js";

/** Run one SQL statement with `$n` parameters. */
export interface Queryable {
  query<R extends pg.QueryResultRow = pg.QueryResultRow>(text: string, values?: unknown[]): Promise<pg.QueryResult<R>>;
}

/** What the app needs from PostgreSQL: single statements, and a transaction on one connection. */
export interface Database extends Queryable {
  /** BEGIN, run `fn` on one connection, COMMIT; ROLLBACK if it throws. */
  transaction<T>(fn: (tx: Queryable) => Promise<T>): Promise<T>;
  end(): Promise<void>;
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

export function createDatabase(db: Config["db"], options: { pgOptions?: string } = {}): Database {
  const pool = createPool(db, options);
  return {
    query<R extends pg.QueryResultRow = pg.QueryResultRow>(text: string, values?: unknown[]) {
      return pool.query<R>(text, values);
    },
    async transaction<T>(fn: (tx: Queryable) => Promise<T>): Promise<T> {
      const client = await pool.connect();
      try {
        await client.query("BEGIN");
        const result = await fn(client);
        await client.query("COMMIT");
        return result;
      } catch (e) {
        await client.query("ROLLBACK").catch(() => {});
        throw e;
      } finally {
        client.release();
      }
    },
    end: () => pool.end(),
  };
}
