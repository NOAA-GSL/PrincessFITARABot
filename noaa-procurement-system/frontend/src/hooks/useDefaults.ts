import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import toast from 'react-hot-toast';
import { defaultsApi } from '@/api/defaults';
import type { Defaults } from '@/types';

export const defaultsKey = ['defaults'] as const;

export function useDefaults() {
  return useQuery({
    queryKey: defaultsKey,
    queryFn: defaultsApi.get,
    // Defaults only change via useUpdateDefaults (which calls setQueryData),
    // so we never need to refetch — and refetching mid-edit would clobber
    // unsaved changes via Settings.tsx's reset(data) effect.
    staleTime: Infinity,
  });
}

export function useUpdateDefaults() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: Defaults) => defaultsApi.update(data),
    onSuccess: (data) => {
      qc.setQueryData(defaultsKey, data);
      toast.success('Settings saved.');
    },
    // Errors are surfaced by the global MutationCache.onError in lib/queryClient.ts.
  });
}
