import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { estimatesApi } from '@/api/estimates';
import { intakeKey } from './useIntake';
import { intakesKey } from './useIntakes';
import type {
  EstimateResponse,
  EstimateSeedRequest,
  EstimateLineInput,
  EstimateLineUpdate,
  PriceSourceInput,
} from '@/types';

export const estimateKey = (intakeId: string) => ['estimate', intakeId] as const;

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

  // Every endpoint returns the full estimate, so replace the cache with it.
  // The intake's estimated_value is derived from the estimate, so refresh it too.
  const onSuccess = (estimate: EstimateResponse) => {
    qc.setQueryData(estimateKey(intakeId), estimate);
    qc.invalidateQueries({ queryKey: intakeKey(intakeId) });
    qc.invalidateQueries({ queryKey: intakesKey });
  };

  const seed = useMutation({
    mutationFn: (request: EstimateSeedRequest) => estimatesApi.seed(intakeId, request),
    onSuccess,
  });
  const addLine = useMutation({
    mutationFn: (line: EstimateLineInput) => estimatesApi.addLine(intakeId, line),
    onSuccess,
  });
  const updateLine = useMutation({
    mutationFn: (p: { lineId: string; data: EstimateLineUpdate }) =>
      estimatesApi.updateLine(intakeId, p.lineId, p.data),
    onSuccess,
  });
  const deleteLine = useMutation({
    mutationFn: (lineId: string) => estimatesApi.deleteLine(intakeId, lineId),
    onSuccess,
  });
  const addSource = useMutation({
    mutationFn: (p: { lineId: string; source: PriceSourceInput }) =>
      estimatesApi.addSource(intakeId, p.lineId, p.source),
    onSuccess,
  });
  const updateSource = useMutation({
    mutationFn: (p: { lineId: string; sourceId: string; data: Partial<PriceSourceInput> }) =>
      estimatesApi.updateSource(intakeId, p.lineId, p.sourceId, p.data),
    onSuccess,
  });
  const deleteSource = useMutation({
    mutationFn: (p: { lineId: string; sourceId: string }) =>
      estimatesApi.deleteSource(intakeId, p.lineId, p.sourceId),
    onSuccess,
  });

  return { seed, addLine, updateLine, deleteLine, addSource, updateSource, deleteSource };
}

export type EstimateMutations = ReturnType<typeof useEstimateMutations>;
