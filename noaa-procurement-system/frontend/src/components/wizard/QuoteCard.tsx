import { useState } from 'react';
import { FileText, ChevronDown, ChevronUp } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Card, CardBody } from '@/components/ui/Card';
import { Spinner } from '@/components/ui/Spinner';
import { QuoteEditForm } from './QuoteEditForm';
import type { QuoteAnalysisResponse, ExtractedQuoteData } from '@/types';

interface QuoteCardProps {
  quote: QuoteAnalysisResponse;
  isAnalyzing: boolean;
  isSaving: boolean;
  isSelected: boolean;
  /** Disables "Use this quote" while a previous choice is still being saved. */
  disabled?: boolean;
  onAnalyze: () => void;
  onSave: (data: ExtractedQuoteData) => void;
  onUse: () => void;
}

export function QuoteCard({ quote, isAnalyzing, isSaving, isSelected, disabled, onAnalyze, onSave, onUse }: QuoteCardProps) {
  const [expanded, setExpanded] = useState(false);
  const status = isAnalyzing ? 'analyzing' : quote.status;

  return (
    <Card>
      <CardBody>
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <FileText className="h-5 w-5 text-gray-400" />
            <div>
              <p className="text-sm font-medium text-gray-900">{quote.filename ?? quote.quote_id}</p>
              <p className="text-xs text-gray-500">Status: {status}{isSelected && ' · selected'}</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {status === 'uploaded' && (
              <Button size="sm" variant="secondary" onClick={onAnalyze} disabled={isAnalyzing}>
                {isAnalyzing && <Spinner className="h-3 w-3 mr-1" />}
                Analyze
              </Button>
            )}
            {status === 'completed' && (
              <>
                <Button size="sm" variant="ghost" onClick={() => setExpanded((v) => !v)}>
                  {expanded ? <ChevronUp className="h-3 w-3 mr-1" /> : <ChevronDown className="h-3 w-3 mr-1" />}
                  {expanded ? 'Collapse' : 'Edit'}
                </Button>
                <Button size="sm" onClick={onUse} disabled={isSelected || disabled}>{isSelected ? 'Selected' : 'Use this quote'}</Button>
              </>
            )}
          </div>
        </div>
        {expanded && status === 'completed' && (
          <div className="mt-4">
            <QuoteEditForm
              initial={quote.extracted_data ?? null}
              onSave={(data) => { onSave(data); setExpanded(false); }}
              onCancel={() => setExpanded(false)}
              isSubmitting={isSaving}
            />
          </div>
        )}
      </CardBody>
    </Card>
  );
}
