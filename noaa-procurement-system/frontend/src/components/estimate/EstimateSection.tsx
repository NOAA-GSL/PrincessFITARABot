import { EstimateEditor } from './EstimateEditor';
import { OptOutControl, VendorQuoteSummary } from './VendorQuoteBasis';
import { useHealth } from '@/hooks/useHealth';
import { useUpdateIntake } from '@/hooks/useIntake';
import { useQuote } from '@/hooks/useQuotes';
import { effectivePriceBasis } from '@/lib/priceBasis';
import type { IntakeData, IntakePriceBasis } from '@/types';

interface EstimateSectionProps {
  intakeId: string;
  quoteId: string | null;
  intake: IntakeData;
}

/**
 * The estimate editor, with the vendor-quote opt-out where price research is
 * manual. An opted-out intake shows what it will be priced from instead.
 * Shared by the wizard's Estimate step and the quick-start review screen.
 */
export function EstimateSection({ intakeId, quoteId, intake }: EstimateSectionProps) {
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

  if (basis === 'vendor_quote') {
    return (
      <VendorQuoteSummary
        quote={quote}
        busy={updateIntake.isPending}
        onUseEstimate={() => setBasis('independent_estimate')}
      />
    );
  }

  return (
    <div className="space-y-4">
      <EstimateEditor intakeId={intakeId} quoteId={quoteId} />
      {researchMode === 'manual' && (
        <OptOutControl quote={quote} loading={quoteQuery.isLoading} busy={updateIntake.isPending} onSkip={() => setBasis('vendor_quote')} />
      )}
    </div>
  );
}
