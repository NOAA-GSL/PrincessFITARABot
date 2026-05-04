import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { quotesApi } from '@/api/quotes';
import type { ExtractedQuoteData } from '@/types';

export const quotesByIntakeKey = (intakeId: string) => ['quotes', intakeId] as const;
export const quoteKey = (quoteId: string) => ['quote', quoteId] as const;

export function useQuotesByIntake(intakeId: string | undefined) {
  return useQuery({
    queryKey: quotesByIntakeKey(intakeId ?? ''),
    queryFn: () => quotesApi.listByIntake(intakeId!),
    enabled: !!intakeId,
  });
}

export function useQuote(quoteId: string | undefined) {
  return useQuery({
    queryKey: quoteKey(quoteId ?? ''),
    queryFn: () => quotesApi.getById(quoteId!),
    enabled: !!quoteId,
  });
}

export function useUploadQuote(intakeId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => quotesApi.upload(file, intakeId),
    onSuccess: () => qc.invalidateQueries({ queryKey: quotesByIntakeKey(intakeId) }),
  });
}

export function useAnalyzeQuote(intakeId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (quoteId: string) => quotesApi.analyze(quoteId),
    onSuccess: () => qc.invalidateQueries({ queryKey: quotesByIntakeKey(intakeId) }),
  });
}

export function useUpdateQuote(intakeId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (params: { quoteId: string; data: ExtractedQuoteData }) =>
      quotesApi.update(params.quoteId, params.data),
    onSuccess: (updated, vars) => {
      qc.invalidateQueries({ queryKey: quotesByIntakeKey(intakeId) });
      qc.setQueryData(quoteKey(vars.quoteId), updated);
    },
  });
}
