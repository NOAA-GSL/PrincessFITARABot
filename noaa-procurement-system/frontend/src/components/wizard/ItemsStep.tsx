import { useState } from 'react';
import { Link } from 'react-router';
import { useQuotesByIntake, useUploadQuote, useAnalyzeQuote, useUpdateQuote } from '@/hooks/useQuotes';
import { Skeleton } from '@/components/ui/Skeleton';
import { Button } from '@/components/ui/Button';
import { QuoteUploadZone } from './QuoteUploadZone';
import { QuoteCard } from './QuoteCard';
import { WizardNav } from './WizardNav';
import { toast } from '@/lib/toast';
import { isPeriodDate, suggestRequirementKind, REQUIREMENT_KIND_LABELS } from '@/lib/classify';
import type { IntakeData } from '@/types';

interface ItemsStepProps {
  intakeId: string;
  intake: Pick<IntakeData, 'requirement_kind' | 'requirement_kind_reason'>;
  selectedQuoteId: string | null;
  /** True once the intake has an estimate (seeded from a quote or by hand). */
  hasEstimate: boolean;
  onQuoteSelected: (quoteId: string) => void;
  onEnterByHand: () => void;
  onNext: () => void;
  onBack: () => void;
  isSubmitting?: boolean;
}

/**
 * Establishes what is being bought. A quote supplies the items (description,
 * part number, quantity); its prices are kept on the quote and never used in
 * the estimate. Items can also be entered by hand with no quote at all.
 */
export function ItemsStep({
  intakeId, intake, selectedQuoteId, hasEstimate, onQuoteSelected, onEnterByHand, onNext, onBack, isSubmitting,
}: ItemsStepProps) {
  const quotesQuery = useQuotesByIntake(intakeId);
  const upload = useUploadQuote(intakeId);
  const analyze = useAnalyzeQuote(intakeId);
  const update = useUpdateQuote(intakeId);

  const [analyzingId, setAnalyzingId] = useState<string | null>(null);
  const [savingId, setSavingId] = useState<string | null>(null);

  const quotes = quotesQuery.data ?? [];

  // The intake's kind, chosen or only suggested from the title, is never
  // overwritten here, but the quote may disagree; say so for as long as it
  // does, with the quote's reason. Only quote signals count (empty title), and
  // only an explicit kind or a real period, so the title is not re-litigated.
  const analysed = quotes.find((q) => q.quote_id === selectedQuoteId && q.extracted_data)
    ?? quotes.find((q) => q.extracted_data);
  const quoteSuggestion = analysed?.extracted_data ? suggestRequirementKind('', analysed.extracted_data) : null;
  const disagreement = quoteSuggestion
    && quoteSuggestion.kind !== intake.requirement_kind
    && (analysed?.extracted_data?.requirement_kind
      || (isPeriodDate(analysed?.extracted_data?.period_start) && isPeriodDate(analysed?.extracted_data?.period_end)))
    ? quoteSuggestion : null;

  async function handleFiles(files: File[]) {
    for (const f of files) {
      try {
        await upload.mutateAsync(f);
        toast.success(`Uploaded ${f.name}`);
      } catch {
        // mutation onError fires the toast already
      }
    }
  }

  async function handleAnalyze(quoteId: string) {
    setAnalyzingId(quoteId);
    try {
      await analyze.mutateAsync(quoteId);
      toast.success('Quote analyzed');
    } finally {
      setAnalyzingId(null);
    }
  }

  return (
    <div className="space-y-4">
      <p className="text-sm text-gray-600">
        Upload a quote to pull in the items being procured, or enter them by hand. Quote prices are
        kept for reference only: the cost estimate is built from independent sources in the next step.
      </p>

      {disagreement && (
        <p role="status" className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          The quote looks like a {REQUIREMENT_KIND_LABELS[disagreement.kind].toLowerCase()}:{' '}
          {disagreement.reason.replace(/\.?\s*$/, '.')}
          {/* No leaving the step while a save is in flight, the same way Back is disabled then. */}
          {!isSubmitting && (
            <>{' '}<Link to={`/new/${intakeId}`} className="underline">Change this on the Intake step.</Link></>
          )}
        </p>
      )}

      <QuoteUploadZone onFiles={handleFiles} disabled={upload.isPending} />

      {quotesQuery.isLoading ? (
        <div className="space-y-2">
          <Skeleton className="h-20 w-full" />
          <Skeleton className="h-20 w-full" />
        </div>
      ) : quotes.length === 0 ? (
        <p className="text-sm text-gray-500">No quotes uploaded yet.</p>
      ) : (
        <div className="space-y-3">
          {quotes.map((q) => (
            <QuoteCard
              key={q.quote_id}
              quote={q}
              isAnalyzing={analyzingId === q.quote_id}
              isSaving={savingId === q.quote_id}
              // A quote only counts as chosen once the estimate exists. A draft
              // saved before estimates existed still has to pick it again.
              isSelected={hasEstimate && selectedQuoteId === q.quote_id}
              disabled={isSubmitting}
              onAnalyze={() => handleAnalyze(q.quote_id)}
              onSave={async (data) => {
                setSavingId(q.quote_id);
                try {
                  await update.mutateAsync({ quoteId: q.quote_id, data });
                  toast.success('Quote saved');
                } finally {
                  setSavingId(null);
                }
              }}
              onUse={() => onQuoteSelected(q.quote_id)}
            />
          ))}
        </div>
      )}

      <div className="flex items-center justify-between rounded-md border border-dashed border-gray-300 px-4 py-3">
        <p className="text-sm text-gray-600">No quote? List the items yourself in the next step.</p>
        <Button variant="secondary" size="sm" onClick={onEnterByHand} disabled={isSubmitting}>
          Enter items by hand
        </Button>
      </div>

      <WizardNav onBack={onBack} onNext={onNext} nextDisabled={!hasEstimate} isSubmitting={isSubmitting} />
    </div>
  );
}
