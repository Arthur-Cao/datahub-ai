import { QueryCache, QueryClient } from "@tanstack/react-query";
import { ApiError } from "./api/client";
import { ME_KEY } from "./auth";

/**
 * One cache for the app. If any request answers 401 (session expired or revoked), forget the current user:
 * RequireAuth then sends the browser to the login page. Client errors (4xx) are not retried.
 */
export function createQueryClient({ retries = 1 }: { retries?: number } = {}): QueryClient {
  const client: QueryClient = new QueryClient({
    queryCache: new QueryCache({
      onError: (error, query) => {
        if (error instanceof ApiError && error.status === 401 && query.queryKey[0] !== ME_KEY[0]) {
          client.setQueryData(ME_KEY, null);
        }
      },
    }),
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        refetchOnWindowFocus: false,
        retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < retries,
      },
    },
  });
  return client;
}
