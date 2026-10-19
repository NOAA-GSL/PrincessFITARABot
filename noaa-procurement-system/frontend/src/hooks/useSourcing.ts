import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { sourcingApi } from '@/api/sourcing';
import { isSourcingRunning } from '@/lib/sourcing';
import { intakeKey } from './useIntake';
import { sourcingKey } from './sourcingKey';
import type { SourcingCheckKey, SourcingDecisionRequest, SourcingResponse } from '@/types';

export { sourcingKey };

const POLL_MS = 2000;
const ERROR_POLL_MS = 10_000;

export function useSourcing(intakeId: string | undefined, options: { pollMs?: number } = {}) {
  const qc = useQueryClient();
  const pollMs = options.pollMs ?? POLL_MS;
  return useQuery({
    queryKey: sourcingKey(intakeId ?? ''),
    queryFn: async () => {
      const fetched = await sourcingApi.get(intakeId!);
      // A read answered before a later write must not put the older state back.
      // Revisions only order responses within one file: the backend rebuilds a
      // corrupt file with a new created_at and revision 1, which must win.
      const cached = qc.getQueryData<SourcingResponse>(sourcingKey(intakeId!));
      return cached && cached.created_at === fetched.created_at && cached.revision > fetched.revision
        ? cached : fetched;
    },
    enabled: !!intakeId,
    refetchInterval: (query) => {
      if (!isSourcingRunning(query.state.data)) return false;
      return query.state.status === 'error' ? ERROR_POLL_MS : pollMs;
    },
  });
}

export function useSourcingMutations(intakeId: string) {
  const qc = useQueryClient();
  const onSuccess = (sourcing: SourcingResponse) => {
    qc.setQueryData<SourcingResponse>(sourcingKey(intakeId), (current) =>
      // Revision orders responses within one file only (a rebuilt file has a new created_at).
      current && current.created_at === sourcing.created_at && current.revision > sourcing.revision
        ? current : sourcing);
  };
  return {
    run: useMutation({
      mutationFn: (body: { entry_ids?: string[]; force?: boolean }) => sourcingApi.run(intakeId, body),
      onSuccess,
    }),
    setDecision: useMutation({
      mutationFn: (v: { entryId: string; check: SourcingCheckKey; body: SourcingDecisionRequest }) =>
        sourcingApi.setDecision(intakeId, v.entryId, v.check, v.body),
      onSuccess,
    }),
    clearDecision: useMutation({
      mutationFn: (v: { entryId: string; check: SourcingCheckKey }) =>
        sourcingApi.clearDecision(intakeId, v.entryId, v.check),
      onSuccess,
    }),
    suggestFields: useMutation({
      mutationFn: () => sourcingApi.suggestFields(intakeId),
      onSuccess: (intake) => {
        qc.setQueryData(intakeKey(intakeId), intake);
        qc.invalidateQueries({ queryKey: sourcingKey(intakeId) });
      },
    }),
  };
}
