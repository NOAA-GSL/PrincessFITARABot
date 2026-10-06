import { useState } from 'react';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { ChecklistPreview } from '@/components/packages/ChecklistPreview';
import { WizardNav } from './WizardNav';
import { useChecklistPreview } from '@/hooks/useIntake';
import { formatEstimatedValue } from '@/lib/format';
import { REQUIREMENT_KIND_LABELS } from '@/lib/classify';
import type { IntakeData } from '@/types';

interface GenerateStepProps {
  intakeId: string;
  intake: Pick<IntakeData, 'requisition_number' | 'procurement_name' | 'contract_type' | 'requirement_kind' | 'estimated_value'>;
  onBack: () => void;
  onGenerate: (flags: { convert_to_pdf: boolean }) => void | Promise<void>;
  isSubmitting?: boolean;
}

export function GenerateStep({ intakeId, intake, onBack, onGenerate, isSubmitting }: GenerateStepProps) {
  const [convertToPdf, setConvertToPdf] = useState(true);
  const preview = useChecklistPreview(intakeId);

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader><CardTitle>Review</CardTitle></CardHeader>
        <CardBody>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
            <dt className="text-gray-500">Requisition #</dt><dd className="text-gray-900 font-medium">{intake.requisition_number}</dd>
            <dt className="text-gray-500">Procurement name</dt><dd className="text-gray-900">{intake.procurement_name}</dd>
            <dt className="text-gray-500">Contract / Requirement</dt>
            <dd className="text-gray-900">{intake.contract_type} / {REQUIREMENT_KIND_LABELS[intake.requirement_kind]}</dd>
            {intake.estimated_value && (<>
              <dt className="text-gray-500">Estimated value</dt><dd className="text-gray-900">{formatEstimatedValue(intake.estimated_value)}</dd>
            </>)}
          </dl>
        </CardBody>
      </Card>

      <Card>
        <CardHeader><CardTitle>This package will include</CardTitle></CardHeader>
        <CardBody>
          <ChecklistPreview entries={preview.data?.entries} isLoading={preview.isLoading} error={preview.error} />
        </CardBody>
      </Card>

      <Card>
        <CardHeader><CardTitle>Generation options</CardTitle></CardHeader>
        <CardBody className="space-y-2">
          <label className="flex items-center gap-2">
            <Checkbox
              checked={convertToPdf}
              onChange={(e) => setConvertToPdf(e.target.checked)}
              aria-label="Convert to PDF"
            />
            <span className="text-sm text-gray-700">Convert to PDF</span>
          </label>
        </CardBody>
      </Card>

      <WizardNav
        onBack={onBack}
        onNext={() => onGenerate({ convert_to_pdf: convertToPdf })}
        nextLabel="Generate"
        isSubmitting={isSubmitting}
      />
    </div>
  );
}
