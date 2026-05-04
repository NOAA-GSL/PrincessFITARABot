import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import toast from 'react-hot-toast';
import { defaultsApi } from '@/api/defaults';
import type { Defaults } from '@/types';

export const defaultsKey = ['defaults'] as const;

export function useDefaults() {
  return useQuery({
    queryKey: defaultsKey,
    queryFn: defaultsApi.get,
    staleTime: 60_000,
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
    onError: (err: unknown) => {
      const msg = (err as { message?: string })?.message || 'Failed to save settings';
      toast.error(msg);
    },
  });
}
