import { ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button } from '@/components/ui/Button';
import { Spinner } from '@/components/ui/Spinner';

interface WizardNavProps {
  onBack?: () => void;
  onNext?: () => void;
  nextLabel?: string;
  nextDisabled?: boolean;
  isSubmitting?: boolean;
  rightExtra?: ReactNode;
}

export function WizardNav({
  onBack,
  onNext,
  nextLabel = 'Next',
  nextDisabled = false,
  isSubmitting = false,
  rightExtra,
}: WizardNavProps) {
  const navigate = useNavigate();
  return (
    <div className="flex items-center justify-between pt-6 border-t border-gray-200 mt-6">
      <Button variant="ghost" onClick={() => navigate('/')}>Save & exit</Button>
      <div className="flex items-center gap-2">
        {rightExtra}
        {onBack && (
          <Button variant="secondary" onClick={onBack} disabled={isSubmitting}>
            Back
          </Button>
        )}
        {onNext && (
          <Button onClick={onNext} disabled={nextDisabled || isSubmitting}>
            {isSubmitting && <Spinner className="h-4 w-4 mr-2" />}
            {nextLabel}
          </Button>
        )}
      </div>
    </div>
  );
}
