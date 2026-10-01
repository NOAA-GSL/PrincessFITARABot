import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { EstimateEditor } from '@/components/estimate/EstimateEditor';
import { useEstimateIsSaving } from '@/hooks/useEstimate';
import { WizardNav } from './WizardNav';

interface EstimateStepProps {
  intakeId: string;
  quoteId: string | null;
  /** True when every line is priced; gates Next. */
  ready: boolean;
  onNext: () => void;
  onBack: () => void;
  isSubmitting?: boolean;
}

export function EstimateStep({ intakeId, quoteId, ready, onNext, onBack, isSubmitting }: EstimateStepProps) {
  // `ready` describes the last saved state; wait for edits in flight to land.
  const isSaving = useEstimateIsSaving(intakeId);
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>Independent cost estimate</CardTitle>
        </CardHeader>
        <CardBody>
          <EstimateEditor intakeId={intakeId} quoteId={quoteId} />
        </CardBody>
      </Card>
      <WizardNav onBack={onBack} onNext={onNext} nextDisabled={!ready || isSaving} isSubmitting={isSubmitting} />
    </div>
  );
}
