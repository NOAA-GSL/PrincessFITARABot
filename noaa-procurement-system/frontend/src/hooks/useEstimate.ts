import { useIsMutating, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { estimatesApi } from '@/api/estimates';
import { estimateKey } from './estimateKey';
import { intakeKey } from './useIntake';
import { intakesKey } from './useIntakes';
import type {
  EstimateResponse,
  EstimateSeedRequest,
  EstimateLineInput,
  EstimateLineUpdate,
  PriceSourceInput,
} from '@/types';

export { estimateKey };

/** `data` is null when the intake has no estimate yet. */
export function useEstimate(intakeId: string | undefined) {
  return useQuery({
    queryKey: estimateKey(intakeId ?? ''),
    queryFn: () => estimatesApi.get(intakeId!),
    enabled: !!intakeId,
  });
}

export function useEstimateMutations(intakeId: string) {
  const qc = useQueryClient();

  // Shared so callers can tell when any estimate change is still in flight.
  const mutationKey = estimateKey(intakeId);

  // A read still in flight was answered before this change; cancel it so it
  // cannot land afterwards and put the older estimate back.
  const onMutate = async () => {
    await qc.cancelQueries({ queryKey: estimateKey(intakeId) });
  };

  // Every endpoint returns the full estimate, so replace the cache with it,
  // unless a response from a later change has already landed (two requests can
  // finish out of order). Order by revision, which the backend counts under its
  // write lock; timestamps come from replicas whose clocks can differ. The
  // intake's estimated_value is derived from the estimate, so refresh it too.
  const onSuccess = (estimate: EstimateResponse) => {
    qc.setQueryData<EstimateResponse | null>(estimateKey(intakeId), (current) =>
      current && current.revision > estimate.revision ? current : estimate);
    qc.invalidateQueries({ queryKey: intakeKey(intakeId) });
    qc.invalidateQueries({ queryKey: intakesKey });
  };

  const seed = useMutation({
    mutationKey,
    mutationFn: (request: EstimateSeedRequest) => estimatesApi.seed(intakeId, request),
    onMutate,
    onSuccess,
  });
  const addLine = useMutation({
    mutationKey,
    mutationFn: (line: EstimateLineInput) => estimatesApi.addLine(intakeId, line),
    onMutate,
    onSuccess,
  });
  const updateLine = useMutation({
    mutationKey,
    mutationFn: (p: { lineId: string; data: EstimateLineUpdate }) =>
      estimatesApi.updateLine(intakeId, p.lineId, p.data),
    onMutate,
    onSuccess,
  });
  const deleteLine = useMutation({
    mutationKey,
    mutationFn: (lineId: string) => estimatesApi.deleteLine(intakeId, lineId),
    onMutate,
    onSuccess,
  });
  const addSource = useMutation({
    mutationKey,
    mutationFn: (p: { lineId: string; source: PriceSourceInput }) =>
      estimatesApi.addSource(intakeId, p.lineId, p.source),
    onMutate,
    onSuccess,
  });
  const updateSource = useMutation({
    mutationKey,
    mutationFn: (p: { lineId: string; sourceId: string; data: Partial<PriceSourceInput> }) =>
      estimatesApi.updateSource(intakeId, p.lineId, p.sourceId, p.data),
    onMutate,
    onSuccess,
  });
  const deleteSource = useMutation({
    mutationKey,
    mutationFn: (p: { lineId: string; sourceId: string }) =>
      estimatesApi.deleteSource(intakeId, p.lineId, p.sourceId),
    onMutate,
    onSuccess,
  });

  return { seed, addLine, updateLine, deleteLine, addSource, updateSource, deleteSource };
}

export type EstimateMutations = ReturnType<typeof useEstimateMutations>;

/** True while any change to this intake's estimate is still being saved. */
export function useEstimateIsSaving(intakeId: string): boolean {
  return useIsMutating({ mutationKey: estimateKey(intakeId) }) > 0;
}
