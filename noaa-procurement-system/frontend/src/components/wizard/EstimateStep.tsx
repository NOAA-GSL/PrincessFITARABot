import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { EstimateSection } from '@/components/estimate/EstimateSection';
import { useEstimateIsSaving } from '@/hooks/useEstimate';
import { WizardNav } from './WizardNav';
import type { IntakeData } from '@/types';

interface EstimateStepProps {
  intakeId: string;
  quoteId: string | null;
  intake: IntakeData;
  /** True when the package can be priced: every line is priced, or the intake is opted out. */
  ready: boolean;
  onNext: () => void;
  onBack: () => void;
  isSubmitting?: boolean;
}

export function EstimateStep({ intakeId, quoteId, intake, ready, onNext, onBack, isSubmitting }: EstimateStepProps) {
  // `ready` describes the last saved state; wait for edits in flight to land.
  const isSaving = useEstimateIsSaving(intakeId);
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>Independent cost estimate</CardTitle>
        </CardHeader>
        <CardBody>
          <EstimateSection intakeId={intakeId} quoteId={quoteId} intake={intake} />
        </CardBody>
      </Card>
      <WizardNav onBack={onBack} onNext={onNext} nextDisabled={!ready || isSaving} isSubmitting={isSubmitting} />
    </div>
  );
}
