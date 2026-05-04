import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { intakeApi, CreateIntakeRequest, UpdateIntakeRequest } from '@/api/intake';
import { intakesKey } from './useIntakes';

export const intakeKey = (id: string) => ['intake', id] as const;

export function useIntake(id: string | undefined) {
  return useQuery({
    queryKey: intakeKey(id ?? ''),
    queryFn: () => intakeApi.getById(id!),
    enabled: !!id,
  });
}

export function useCreateIntake() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: CreateIntakeRequest) => intakeApi.create(data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: intakesKey });
    },
  });
}

export function useUpdateIntake(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: UpdateIntakeRequest) => intakeApi.update(id, data),
    onSuccess: (updated) => {
      qc.setQueryData(intakeKey(id), updated);
      qc.invalidateQueries({ queryKey: intakesKey });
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
    },
  });
}
