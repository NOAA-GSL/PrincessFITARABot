import { useState } from 'react';
import { useQuotesByIntake, useUploadQuote, useAnalyzeQuote, useUpdateQuote } from '@/hooks/useQuotes';
import { Skeleton } from '@/components/ui/Skeleton';
import { Button } from '@/components/ui/Button';
import { QuoteUploadZone } from './QuoteUploadZone';
import { QuoteCard } from './QuoteCard';
import { WizardNav } from './WizardNav';
import { toast } from '@/lib/toast';

interface ItemsStepProps {
  intakeId: string;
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
  intakeId, selectedQuoteId, hasEstimate, onQuoteSelected, onEnterByHand, onNext, onBack, isSubmitting,
}: ItemsStepProps) {
  const quotesQuery = useQuotesByIntake(intakeId);
  const upload = useUploadQuote(intakeId);
  const analyze = useAnalyzeQuote(intakeId);
  const update = useUpdateQuote(intakeId);

  const [analyzingId, setAnalyzingId] = useState<string | null>(null);
  const [savingId, setSavingId] = useState<string | null>(null);

  const quotes = quotesQuery.data ?? [];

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
