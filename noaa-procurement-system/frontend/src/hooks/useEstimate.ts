import { useIsMutating, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { estimatesApi } from '@/api/estimates';
import { isResearching } from '@/lib/estimate';
import { estimateKey } from './estimateKey';
import { intakeKey } from './useIntake';
import { intakesKey } from './useIntakes';
import type {
  EstimateResponse,
  EstimateSeedRequest,
  EstimateLineInput,
  EstimateLineUpdate,
  PriceSourceInput,
  ResearchRequest,
} from '@/types';

export { estimateKey };

/** How often the estimate is re-read while the agent is researching. */
const RESEARCH_POLL_MS = 2000;

/** `data` is null when the intake has no estimate yet. */
export function useEstimate(intakeId: string | undefined, options: { pollMs?: number } = {}) {
  const qc = useQueryClient();
  const pollMs = options.pollMs ?? RESEARCH_POLL_MS;
  return useQuery({
    queryKey: estimateKey(intakeId ?? ''),
    queryFn: async () => {
      const fetched = await estimatesApi.get(intakeId!);
      // A read answered before a later write must not put the older state back.
      const cached = qc.getQueryData<EstimateResponse | null>(estimateKey(intakeId!));
      return fetched && cached && cached.revision > fetched.revision ? cached : fetched;
    },
    enabled: !!intakeId,
    // Research results arrive in the background, one line at a time.
    refetchInterval: (query) => (isResearching(query.state.data) ? pollMs : false),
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
  const research = useMutation({
    mutationKey,
    mutationFn: (request: ResearchRequest = {}) => estimatesApi.research(intakeId, request),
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

  return { seed, research, addLine, updateLine, deleteLine, addSource, updateSource, deleteSource };
}

export type EstimateMutations = ReturnType<typeof useEstimateMutations>;

/** True while any change to this intake's estimate is still being saved. */
export function useEstimateIsSaving(intakeId: string): boolean {
  return useIsMutating({ mutationKey: estimateKey(intakeId) }) > 0;
}
