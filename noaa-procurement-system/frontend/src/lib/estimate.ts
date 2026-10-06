import type { EstimateLine, EstimateResponse, PriceBasis, SourceType } from '@/types';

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
  vendor_quote: 'From vendor quote',
};

// Bounds mirror backend/app/models/estimate.py.
const MIN_UNIT_PRICE = 0.01;
const MAX_UNIT_PRICE = 1_000_000_000;
const MAX_QUANTITY = 1_000_000;

/** `validate` rule for a unit price input registered with valueAsNumber. */
export function validateUnitPrice(v: number): true | string {
  if (!Number.isFinite(v) || v < MIN_UNIT_PRICE) return 'Enter a price of at least $0.01';
  return v <= MAX_UNIT_PRICE || 'Enter a price of at most $1,000,000,000';
}

/** `validate` rule for a quantity input registered with valueAsNumber. */
export function validateQuantity(v: number): true | string {
  if (!Number.isInteger(v) || v < 1) return 'Quantity must be a whole number of at least 1';
  return v <= MAX_QUANTITY || 'Quantity must be at most 1,000,000';
}

/** Today's date as YYYY-MM-DD in local time, for date inputs. */
export function todayIso(): string {
  const d = new Date();
  const month = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${d.getFullYear()}-${month}-${day}`;
}

/** True while the agent is still researching any line. */
export function isResearching(estimate: EstimateResponse | null | undefined): boolean {
  return !!estimate?.lines.some((line) => line.research_status === 'running');
}

/**
 * True when "Search again" may run on a line: research has been through it,
 * it is not running now, and the person has not priced it themselves. Mirrors
 * is_target(force=True) in backend/app/research/runner.py.
 */
export function canSearchAgain(line: EstimateLine): boolean {
  if (line.research_status === 'running') return false;
  if (line.manual_unit_price != null || line.sources.some((s) => s.found_by === 'user')) return false;
  return line.research_status === 'done' || line.research_status === 'failed' || line.sources.length > 0;
}

/** The lines the quote's price is on offer for: research finished and found nothing. */
export function quoteOfferLines(estimate: EstimateResponse | null | undefined): EstimateLine[] {
  return estimate?.lines.filter((line) => line.quote_price_offer != null) ?? [];
}

/** "1 line", "3 lines". */
export function linesPhrase(count: number): string {
  return count === 1 ? '1 line' : `${count} lines`;
}
