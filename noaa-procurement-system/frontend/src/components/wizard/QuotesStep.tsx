import { useState } from 'react';
import { useQuotesByIntake, useUploadQuote, useAnalyzeQuote, useUpdateQuote } from '@/hooks/useQuotes';
import { Skeleton } from '@/components/ui/Skeleton';
import { QuoteUploadZone } from './QuoteUploadZone';
import { QuoteCard } from './QuoteCard';
import { WizardNav } from './WizardNav';
import { toast } from '@/lib/toast';

interface QuotesStepProps {
  intakeId: string;
  selectedQuoteId: string | null;
  onQuoteSelected: (quoteId: string) => void;
  onBack: () => void;
}

export function QuotesStep({ intakeId, selectedQuoteId, onQuoteSelected, onBack }: QuotesStepProps) {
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
              isSelected={selectedQuoteId === q.quote_id}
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

      <WizardNav onBack={onBack} onNext={() => { /* parent handles navigation when selectedQuoteId is set */ }} nextDisabled={!selectedQuoteId} />
    </div>
  );
}
