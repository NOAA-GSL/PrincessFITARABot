import { useId } from 'react';
import { Button } from '@/components/ui/Button';
import { formatCurrency } from '@/lib/format';
import { NO_QUOTE_PRICES_MESSAGE, quoteHasPrices, quoteTotal, vendorQuoteStatement } from '@/lib/priceBasis';
import type { ExtractedQuoteData } from '@/types';

const CONFIRM_OPT_OUT =
  'Price this package from the vendor quote instead of an independent estimate?\n\n' +
  'The IGCE will state that it is based on the vendor quote and that independent market ' +
  'research was not performed. Procurement may ask for independent pricing later.';

interface OptOutControlProps {
  /** The linked quote's extracted data; null when there is none or it could not be loaded. */
  quote: ExtractedQuoteData | null;
  /** True while the quote is still being fetched. */
  loading: boolean;
  busy: boolean;
  onSkip: () => void;
}

/** Offers the vendor-quote opt-out. Rendered only where price research is manual. */
export function OptOutControl({ quote, loading, busy, onSkip }: OptOutControlProps) {
  const reasonId = useId();
  const reason = loading
    ? 'Loading the quote…'
    : !quote
    ? 'No analysed quote is linked to this procurement'
    : !quoteHasPrices(quote)
      ? 'The linked quote has no prices'
      : undefined;

  function handleSkip() {
    if (!window.confirm(CONFIRM_OPT_OUT)) return;
    onSkip();
  }

  return (
    <div className="flex flex-wrap items-center justify-between gap-4 border-t border-gray-200 pt-4">
      <p className="text-sm text-gray-600">
        Can't price this from independent sources? The package can be priced from the vendor quote
        instead, and the IGCE will say so.
      </p>
      <div className="flex flex-col items-end gap-1">
        <Button
          type="button" variant="ghost" size="sm" disabled={!!reason || busy} title={reason}
          aria-describedby={reason ? reasonId : undefined} onClick={handleSkip}
        >
          Skip the independent estimate
        </Button>
        {reason && <p id={reasonId} className="text-xs text-gray-500">{reason}</p>}
      </div>
    </div>
  );
}

interface VendorQuoteSummaryProps {
  quote: ExtractedQuoteData | null;
  busy: boolean;
  onUseEstimate: () => void;
}

/** What the package will be priced from while the intake is opted out. */
export function VendorQuoteSummary({ quote, busy, onUseEstimate }: VendorQuoteSummaryProps) {
  return (
    <div role="region" aria-label="Priced from the vendor quote"
      className="space-y-3 rounded-md border border-amber-200 bg-amber-50 p-4">
      <p className="text-sm font-semibold text-amber-900">Priced from the vendor quote</p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-sm">
        <dt className="text-gray-500">Vendor</dt>
        <dd className="text-gray-900">{quote?.vendor_name ?? '—'}</dd>
        <dt className="text-gray-500">Quote total</dt>
        <dd className="text-gray-900" data-testid="quote-basis-total">{formatCurrency(quoteTotal(quote))}</dd>
      </dl>
      {quoteTotal(quote) === null && <p className="text-sm text-amber-900">{NO_QUOTE_PRICES_MESSAGE}</p>}
      <p className="text-sm text-gray-700">The IGCE will say: "{vendorQuoteStatement(quote)}"</p>
      <Button type="button" variant="secondary" size="sm" disabled={busy} onClick={onUseEstimate}>
        Use an independent estimate instead
      </Button>
    </div>
  );
}
