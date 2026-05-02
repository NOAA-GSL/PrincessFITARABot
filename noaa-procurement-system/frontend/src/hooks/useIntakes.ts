import { useQuery } from '@tanstack/react-query';
import { intakeApi } from '@/api/intake';

export const intakesKey = ['intakes'] as const;

export function useIntakes() {
  return useQuery({
    queryKey: intakesKey,
    queryFn: () => intakeApi.list(),
  });
}
