import type { ExtractedQuoteData, HealthResponse, IntakeData, IntakePriceBasis } from '@/types';

type ResearchMode = HealthResponse['research_mode'];

/**
 * The quote's total as stated, or the sum of its line items; null unless that
 * is positive. Mirrors backend/app/estimates/basis.py.
 */
export function quoteTotal(quote: ExtractedQuoteData | null | undefined): number | null {
  if (!quote) return null;
  const raw = quote.total_amount || (quote.line_items ?? []).reduce((sum, item) => sum + (item.total || 0), 0);
  const total = Math.round(raw * 100) / 100;
  return total > 0 ? total : null;
}

/** Shown wherever an opted-out procurement's quote has nothing to price from. */
export const NO_QUOTE_PRICES_MESSAGE =
  'The quote has no prices to price from. Add them, or use an independent estimate.';

/** True when an analysed quote has a positive total, stated or summed, to price from. */
export function quoteHasPrices(quote: ExtractedQuoteData | null | undefined): boolean {
  return quoteTotal(quote) !== null;
}

/**
 * The basis generation will honour. The opt-out counts only where price
 * research is manual; where the agent runs, the independent estimate is
 * required. Unknown until the health check has answered.
 */
export function effectivePriceBasis(
  intake: Pick<IntakeData, 'price_basis'> | null | undefined,
  researchMode: ResearchMode | undefined,
): IntakePriceBasis | undefined {
  if (researchMode === undefined) return undefined;
  const optedOut = intake?.price_basis === 'vendor_quote' && researchMode === 'manual';
  return optedOut ? 'vendor_quote' : 'independent_estimate';
}

/** The sentence the IGCE opens with when priced from the quote. Mirrors backend/app/estimates/basis.py. */
export function vendorQuoteStatement(quote: ExtractedQuoteData | null | undefined): string {
  let ref = 'vendor quote';
  if (quote?.quote_number) ref += ` ${quote.quote_number}`;
  if (quote?.vendor_name) ref += ` from ${quote.vendor_name}`;
  if (quote?.quote_date) ref += `, dated ${quote.quote_date}`;
  return `This estimate is based on ${ref}. Independent market research was not performed.`;
}
