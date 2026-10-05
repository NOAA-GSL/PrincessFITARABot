import { useEffect, useState } from 'react';
import { Check } from 'lucide-react';
import { Spinner } from '@/components/ui/Spinner';
import type { ProgressStep } from '@/lib/quickStartOrchestrator';

const STEPS: { key: ProgressStep; label: string }[] = [
  { key: 'create', label: 'Creating intake' },
  { key: 'upload', label: 'Uploading quote' },
  { key: 'analyze', label: 'Analyzing quote' },
  { key: 'research', label: 'Researching prices' },
];

interface QuickStartProgressProps {
  current: ProgressStep;
  /** List the research step. Only where the backend researches prices itself. */
  showResearch?: boolean;
}

export function QuickStartProgress({ current, showResearch = false }: QuickStartProgressProps) {
  const steps = showResearch ? STEPS : STEPS.filter((s) => s.key !== 'research');
  const currentIndex = steps.findIndex((s) => s.key === current);

  // Show "this usually takes 5-15 seconds" hint only after 5s on the analyze step.
  const [showAnalyzeHint, setShowAnalyzeHint] = useState(false);
  useEffect(() => {
    setShowAnalyzeHint(false);
    if (current !== 'analyze') return;
    const t = window.setTimeout(() => setShowAnalyzeHint(true), 5000);
    return () => window.clearTimeout(t);
  }, [current]);

  return (
    <div className="max-w-md mx-auto py-8">
      <ol className="space-y-4">
        {steps.map((step, i) => {
          const state = i < currentIndex ? 'done' : i === currentIndex ? 'active' : 'pending';
          return (
            <li key={step.key} className="flex items-start gap-3">
              <div className="flex-shrink-0 w-6 h-6 flex items-center justify-center">
                {state === 'done' && <Check className="h-5 w-5 text-green-600" aria-label="completed" />}
                {state === 'active' && <Spinner className="h-5 w-5" />}
                {state === 'pending' && <span className="block w-2 h-2 bg-gray-300 rounded-full" aria-label="pending" />}
              </div>
              <div className="flex-1">
                <p className={state === 'pending' ? 'text-sm text-gray-400' : 'text-sm text-gray-900'}>{step.label}</p>
                {state === 'active' && step.key === 'analyze' && showAnalyzeHint && (
                  <p className="text-xs text-gray-500 mt-1">This usually takes 5-15 seconds.</p>
                )}
                {state === 'active' && step.key === 'research' && (
                  <p className="text-xs text-gray-500 mt-1" role="status">
                    Looking up independent prices for each item. This can take a minute or two.
                  </p>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
