import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { packagesApi } from '@/api/packages';
import type { PackageGenerateRequest, PackageResponse } from '@/types';

export const packagesKey = ['packages'] as const;
export const packageKey = (id: string) => ['package', id] as const;

export function usePackages() {
  return useQuery({
    queryKey: packagesKey,
    queryFn: () => packagesApi.list(),
  });
}

export function usePackage(id: string | undefined) {
  return useQuery({
    queryKey: packageKey(id ?? ''),
    queryFn: () => packagesApi.getById(id!),
    enabled: !!id,
    refetchInterval: (q) => {
      const status = (q.state.data as PackageResponse | undefined)?.status;
      return status === 'pending' || status === 'generating' ? 2000 : false;
    },
  });
}

export function useGeneratePackage() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (req: PackageGenerateRequest) => packagesApi.generate(req),
    onSuccess: (pkg) => {
      qc.setQueryData(packageKey(pkg.id), pkg);
      qc.invalidateQueries({ queryKey: packagesKey });
    },
  });
}
