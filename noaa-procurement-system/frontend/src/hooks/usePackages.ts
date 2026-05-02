import { useQuery } from '@tanstack/react-query';
import { packagesApi } from '@/api/packages';

export const packagesKey = ['packages'] as const;

export function usePackages() {
  return useQuery({
    queryKey: packagesKey,
    queryFn: () => packagesApi.list(),
  });
}
