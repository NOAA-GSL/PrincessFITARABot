import { Button } from '@/components/ui/Button';
import { Spinner } from '@/components/ui/Spinner';
import { EstimateEditor } from './EstimateEditor';
import { OptOutControl, VendorQuoteSummary } from './VendorQuoteBasis';
import { useHealth } from '@/hooks/useHealth';
import { useUpdateIntake } from '@/hooks/useIntake';
import { useQuote } from '@/hooks/useQuotes';
import { effectivePriceBasis } from '@/lib/priceBasis';
import type { ExtractedQuoteData, IntakeData, IntakePriceBasis } from '@/types';

interface EstimateSectionProps {
  intakeId: string;
  quoteId: string | null;
  intake: IntakeData;
  /** A newer copy of the quote than the saved one, for the summary only. */
  quote?: ExtractedQuoteData;
}

/**
 * The estimate editor, with the vendor-quote opt-out where price research is
 * manual. An opted-out intake shows what it will be priced from instead.
 * Shared by the wizard's Estimate step and the quick-start review screen.
 */
export function EstimateSection({ intakeId, quoteId, intake, quote: quoteOverride }: EstimateSectionProps) {
  const health = useHealth();
  const researchMode = health.data?.research_mode;
  const quoteQuery = useQuote(quoteId ?? undefined);
  const quote = quoteQuery.data?.extracted_data ?? null;
  const basis = effectivePriceBasis(intake, researchMode);
  const updateIntake = useUpdateIntake(intakeId);

  async function setBasis(next: IntakePriceBasis) {
    try {
      // The backend accepts an opt-out only for an intake with a priced quote.
      // Sending the id lets it validate the quote shown here, as a safeguard.
      const link = next === 'vendor_quote' && quoteId ? { quote_id: quoteId } : {};
      await updateIntake.mutateAsync({ price_basis: next, ...link });
    } catch {
      /* toast handled globally, including the 409 detail */
    }
  }

  // Until /health answers the price basis is unknown; showing the editor now
  // would flash it for an opted-out intake.
  if (health.isPending) {
    return (
      <p className="flex items-center gap-2 text-sm text-gray-700" role="status">
        <Spinner className="h-4 w-4" />
        Checking how prices are researched...
      </p>
    );
  }
  if (health.isError) {
    return (
      <div className="flex items-center gap-3 text-sm text-gray-700">
        <p>Couldn't check how prices are researched.</p>
        <Button type="button" variant="ghost" size="sm" onClick={() => health.refetch()}>
          Retry
        </Button>
      </div>
    );
  }

  if (basis === 'vendor_quote') {
    return (
      <VendorQuoteSummary
        quote={quoteOverride ?? quote}
        busy={updateIntake.isPending}
        onUseEstimate={() => setBasis('independent_estimate')}
      />
    );
  }

  // The opt-out stays on the saved quote: the backend validates that one when it accepts it.
  return (
    <div className="space-y-4">
      <EstimateEditor intakeId={intakeId} quoteId={quoteId} />
      {researchMode === 'manual' && (
        <OptOutControl quote={quote} loading={quoteQuery.isLoading} busy={updateIntake.isPending} onSkip={() => setBasis('vendor_quote')} />
      )}
    </div>
  );
}
