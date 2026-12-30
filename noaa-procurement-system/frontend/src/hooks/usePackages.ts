import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { packagesApi } from '@/api/packages';
import { intakesKey } from '@/hooks/useIntakes';
import type { PackageGenerateRequest, PackageResponse } from '@/types';

export const packagesKey = ['packages'] as const;
export const packageKey = (id: string) => ['package', id] as const;

export function usePackages() {
  return useQuery({
    queryKey: packagesKey,
    queryFn: () => packagesApi.list(),
  });
}

/** A generation is running for the package: its first, or another while the earlier documents stay in place. */
export function isUnderWay(pkg: PackageResponse | undefined): boolean {
  return !!pkg && (pkg.status === 'pending' || pkg.status === 'generating' || pkg.regenerating === true);
}

export function usePackage(id: string | undefined) {
  return useQuery({
    queryKey: packageKey(id ?? ''),
    queryFn: () => packagesApi.getById(id!),
    enabled: !!id,
    refetchInterval: (q) => (isUnderWay(q.state.data as PackageResponse | undefined) ? 2000 : false),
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

export function useDeletePackage() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => packagesApi.delete(id),
    onSuccess: (_, id) => {
      qc.invalidateQueries({ queryKey: packagesKey });
      qc.removeQueries({ queryKey: packageKey(id) });
      // Backend cascades the delete to the linked intake; refresh the
      // intakes list so the dashboard's "In progress" doesn't show a ghost.
      qc.invalidateQueries({ queryKey: intakesKey });
    },
  });
}
