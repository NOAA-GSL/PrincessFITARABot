import type { PriceBasis, SourceType } from '@/types';

export const SOURCE_TYPES: { value: SourceType; label: string }[] = [
  { value: 'gsa_advantage', label: 'GSA Advantage' },
  { value: 'manufacturer_list', label: 'Manufacturer list price' },
  { value: 'manufacturer_quote', label: 'Manufacturer market-research quote' },
  { value: 'commercial_catalog', label: 'Commercial catalog' },
  { value: 'prior_purchase', label: 'Prior purchase' },
  { value: 'other', label: 'Other' },
];

export function sourceTypeLabel(type: SourceType): string {
  return SOURCE_TYPES.find((t) => t.value === type)?.label ?? type;
}

export const BASIS_LABELS: Record<PriceBasis, string> = {
  median: 'Median of sources',
  override: 'Override',
  unsourced: 'No independent source',
};

/** Today's date as YYYY-MM-DD in local time, for date inputs. */
export function todayIso(): string {
  const d = new Date();
  const month = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${d.getFullYear()}-${month}-${day}`;
}
