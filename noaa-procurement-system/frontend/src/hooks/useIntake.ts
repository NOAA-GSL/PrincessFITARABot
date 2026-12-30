import { queryOptions, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { intakeApi, CreateIntakeRequest, UpdateIntakeRequest } from '@/api/intake';
import type { IntakeResponse } from '@/types';
import { estimateKey } from './estimateKey';
import { sourcingKey } from './sourcingKey';
import { intakesKey } from './useIntakes';
import { packagesKey } from './usePackages';

export const intakeKey = (id: string) => ['intake', id] as const;

export const intakeQueryOptions = (id: string | undefined) => queryOptions({
  queryKey: intakeKey(id ?? ''),
  queryFn: async ({ client }) => {
    const fetched = await intakeApi.getById(id!);
    // A read answered before a later save must not put the older intake back.
    // updated_at is a UTC ISO string, so strings order like times.
    const cached = client.getQueryData<IntakeResponse>(intakeKey(id!));
    return cached && cached.updated_at > fetched.updated_at ? cached : fetched;
  },
  enabled: !!id,
});

export function useIntake(id: string | undefined) {
  return useQuery(intakeQueryOptions(id));
}

export function useCreateIntake() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: CreateIntakeRequest) => intakeApi.create(data),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: intakesKey });
      // An id can be used again after a delete. The new intake's estimate starts
      // again at revision 1, which a cached higher revision would shadow.
      qc.removeQueries({ queryKey: estimateKey(created.id) });
    },
  });
}

export const intakeUpdateKey = (id: string) => ['intake', id, 'update'] as const;

export function useUpdateIntake(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationKey: intakeUpdateKey(id),
    // One update of an intake at a time, in the order made.
    scope: { id: `intake-${id}` },
    mutationFn: (data: UpdateIntakeRequest) => intakeApi.update(id, data),
    onSuccess: (updated) => {
      qc.setQueryData(intakeKey(id), updated);
      qc.invalidateQueries({ queryKey: intakesKey });
      // Which checklist items apply follows the saved intake.
      qc.invalidateQueries({ queryKey: checklistPreviewKey(id) });
      // Warnings and checks follow the saved intake (codes, person-checks, kind).
      qc.invalidateQueries({ queryKey: sourcingKey(id) });
    },
  });
}

export function useDeleteIntake() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => intakeApi.delete(id),
    onSuccess: (_, id) => {
      qc.invalidateQueries({ queryKey: intakesKey });
      qc.removeQueries({ queryKey: intakeKey(id) });
      // The backend deletes the estimate with its intake.
      qc.removeQueries({ queryKey: estimateKey(id) });
      qc.removeQueries({ queryKey: sourcingKey(id) });
    },
  });
}

export const checklistPreviewKey = (id: string) => ['intake', id, 'checklist'] as const;

/** Which checklist items apply to the intake as saved. */
export function useChecklistPreview(id: string | undefined) {
  return useQuery({
    queryKey: checklistPreviewKey(id ?? ''),
    queryFn: () => intakeApi.getChecklistPreview(id!),
    enabled: !!id,
  });
}

export function useSetChecklistProvided(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { key: string; provided: boolean; note?: string | null }) =>
      intakeApi.setChecklistProvided(id, vars.key, { provided: vars.provided, note: vars.note ?? null }),
    onSuccess: (updated) => {
      qc.setQueryData(intakeKey(id), updated);
      qc.invalidateQueries({ queryKey: checklistPreviewKey(id) });
      // Packages merge the ticks on read. Returning the refetch keeps the
      // mutation pending until the package on screen shows the new status.
      return Promise.all([
        qc.invalidateQueries({ queryKey: packagesKey }),
        qc.invalidateQueries({ queryKey: ['package'] }),
      ]);
    },
  });
}
