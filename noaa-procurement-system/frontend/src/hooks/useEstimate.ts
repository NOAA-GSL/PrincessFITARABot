import { useIsMutating, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { estimatesApi } from '@/api/estimates';
import { isResearching } from '@/lib/estimate';
import { estimateKey } from './estimateKey';
import { sourcingKey } from './sourcingKey';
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
/** The same, while those reads are failing. */
const RESEARCH_ERROR_POLL_MS = 10_000;

/** `data` is null when the intake has no estimate yet. */
export function useEstimate(
  intakeId: string | undefined,
  options: { pollMs?: number; errorPollMs?: number } = {},
) {
  const qc = useQueryClient();
  const pollMs = options.pollMs ?? RESEARCH_POLL_MS;
  const errorPollMs = options.errorPollMs ?? RESEARCH_ERROR_POLL_MS;
  return useQuery({
    queryKey: estimateKey(intakeId ?? ''),
    queryFn: async () => {
      const fetched = await estimatesApi.get(intakeId!);
      // A read answered before a later write must not put the older state back.
      const cached = qc.getQueryData<EstimateResponse | null>(estimateKey(intakeId!));
      const latest = fetched && cached && cached.revision > fetched.revision ? cached : fetched;
      // Research has just finished, so the total has moved. The intake's
      // estimated_value is derived from it; mutations refresh it, and so must
      // the read that finds the research done.
      if (isResearching(cached) && !isResearching(latest)) {
        qc.invalidateQueries({ queryKey: intakeKey(intakeId!) });
        qc.invalidateQueries({ queryKey: intakesKey });
      }
      return latest;
    },
    enabled: !!intakeId,
    // Research results arrive in the background, one line at a time. Ease off
    // while the server cannot be reached.
    refetchInterval: (query) => {
      if (!isResearching(query.state.data)) return false;
      return query.state.status === 'error' ? errorPollMs : pollMs;
    },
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
    // Sourcing entries follow the estimate's lines.
    qc.invalidateQueries({ queryKey: sourcingKey(intakeId) });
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
  const applyQuotePrices = useMutation({
    mutationKey,
    mutationFn: (lineIds: string[] | null) => estimatesApi.applyQuotePrices(intakeId, lineIds),
    onMutate,
    onSuccess,
  });
  const removeQuotePrice = useMutation({
    mutationKey,
    mutationFn: (lineId: string) => estimatesApi.removeQuotePrice(intakeId, lineId),
    onMutate,
    onSuccess,
  });

  return {
    seed, research, addLine, updateLine, deleteLine, addSource, updateSource, deleteSource,
    applyQuotePrices, removeQuotePrice,
  };
}

export type EstimateMutations = ReturnType<typeof useEstimateMutations>;

/** True while any change to this intake's estimate is still being saved. */
export function useEstimateIsSaving(intakeId: string): boolean {
  return useIsMutating({ mutationKey: estimateKey(intakeId) }) > 0;
}
