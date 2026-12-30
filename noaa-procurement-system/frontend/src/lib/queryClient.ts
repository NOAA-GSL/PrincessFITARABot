import { QueryCache, QueryClient, MutationCache } from '@tanstack/react-query';
import type { AxiosError } from 'axios';
import { toast } from './toast';

function describe(error: unknown): string {
  const ax = error as AxiosError<{ detail?: string }>;
  if (ax?.response) {
    if (ax.response.status === 404) return 'Not found';
    if (ax.response.status === 422) return 'Invalid input';
    if (ax.response.status >= 500) return 'Server error, please retry';
    const detail = ax.response.data?.detail;
    return typeof detail === 'string' ? detail : ax.message;
  }
  if (ax?.request) return 'Network error';
  return (error as Error)?.message ?? 'Unknown error';
}

/** The app's report of a failed mutation. Exported so tests can build a client that behaves alike. */
export function reportMutationError(error: unknown) {
  console.error('Mutation error:', error);
  toast.error(describe(error));
}

/** The mutation cache's handler: a mutation with `meta.silent` reports its own failure. */
export function onMutationError(
  error: unknown, _variables: unknown, _onMutateResult: unknown, mutation: { meta?: Record<string, unknown> },
) {
  if (mutation.meta?.silent) return;
  reportMutationError(error);
}

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      refetchOnWindowFocus: true,
      retry: 1,
    },
  },
  queryCache: new QueryCache({
    onError: (error) => {
      console.error('Query error:', error);
      // Queries render their own inline error UI; no toast (avoids loops).
    },
  }),
  mutationCache: new MutationCache({ onError: onMutationError }),
});
