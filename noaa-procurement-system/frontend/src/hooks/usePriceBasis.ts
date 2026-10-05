import { useHealth } from './useHealth';
import { effectivePriceBasis } from '@/lib/priceBasis';
import type { IntakeData, IntakePriceBasis } from '@/types';

/** The basis generation will honour for this intake; undefined until the health check answers. */
export function useEffectivePriceBasis(
  intake: Pick<IntakeData, 'price_basis'> | null | undefined,
): IntakePriceBasis | undefined {
  const health = useHealth();
  return effectivePriceBasis(intake, health.data?.research_mode);
}
