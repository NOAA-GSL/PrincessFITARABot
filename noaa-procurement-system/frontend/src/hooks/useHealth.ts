import { useQuery } from '@tanstack/react-query';
import { healthApi } from '@/api/health';

export const healthKey = ['health'] as const;

export function useHealth() {
  return useQuery({
    queryKey: healthKey,
    queryFn: healthApi.get,
    staleTime: 5 * 60_000,
  });
}
