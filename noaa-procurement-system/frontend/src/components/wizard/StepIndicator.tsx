import { Check } from 'lucide-react';
import { clsx } from 'clsx';

const STEPS = [
  { num: 1, label: 'Intake' },
  { num: 2, label: 'Items' },
  { num: 3, label: 'Estimate' },
  { num: 4, label: 'Compliance' },
  { num: 5, label: 'Generate' },
];

interface StepIndicatorProps {
  currentStep: number;
}

export function StepIndicator({ currentStep }: StepIndicatorProps) {
  return (
    <ol className="flex items-center w-full gap-2" aria-label="Wizard progress">
      {STEPS.map((step, idx) => {
        const status = step.num < currentStep ? 'completed' : step.num === currentStep ? 'current' : 'locked';
        const aria =
          status === 'completed' ? `${step.label}, completed`
          : status === 'current' ? `${step.label}, current step`
          : `${step.label}, locked`;

        return (
          <li key={step.num} className="flex-1 flex items-center" aria-label={aria}>
            <div
              className={clsx(
                'flex items-center justify-center h-8 w-8 rounded-full text-sm font-semibold shrink-0',
                status === 'completed' && 'bg-green-600 text-white',
                status === 'current' && 'bg-noaa-blue text-white',
                status === 'locked' && 'bg-gray-200 text-gray-500',
              )}
            >
              {status === 'completed' ? <Check className="h-4 w-4" aria-hidden /> : step.num}
            </div>
            <span
              className={clsx(
                'ml-2 text-sm font-medium',
                status === 'current' ? 'text-gray-900' : 'text-gray-500',
              )}
            >
              {step.label}
            </span>
            {idx < STEPS.length - 1 && (
              <div className={clsx('flex-1 h-px mx-3', step.num < currentStep ? 'bg-green-600' : 'bg-gray-200')} aria-hidden />
            )}
          </li>
        );
      })}
    </ol>
  );
}
