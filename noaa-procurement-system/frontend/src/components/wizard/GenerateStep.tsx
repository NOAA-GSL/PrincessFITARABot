import { useState } from 'react';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { WizardNav } from './WizardNav';
import { formatEstimatedValue } from '@/lib/format';
import type { IntakeData } from '@/types';

interface GenerateStepProps {
  intake: Pick<IntakeData, 'requisition_number' | 'procurement_name' | 'contract_type' | 'requirement_type' | 'is_sole_source' | 'estimated_value'>;
  onBack: () => void;
  onGenerate: (flags: { include_sole_source: boolean; convert_to_pdf: boolean }) => void | Promise<void>;
  isSubmitting?: boolean;
}

export function GenerateStep({ intake, onBack, onGenerate, isSubmitting }: GenerateStepProps) {
  const [includeSoleSource, setIncludeSoleSource] = useState(!!intake.is_sole_source);
  const [convertToPdf, setConvertToPdf] = useState(true);

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader><CardTitle>Review</CardTitle></CardHeader>
        <CardBody>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
            <dt className="text-gray-500">Requisition #</dt><dd className="text-gray-900 font-medium">{intake.requisition_number}</dd>
            <dt className="text-gray-500">Procurement name</dt><dd className="text-gray-900">{intake.procurement_name}</dd>
            <dt className="text-gray-500">Contract / Requirement</dt><dd className="text-gray-900">{intake.contract_type} / {intake.requirement_type}</dd>
            {intake.estimated_value && (<>
              <dt className="text-gray-500">Estimated value</dt><dd className="text-gray-900">{formatEstimatedValue(intake.estimated_value)}</dd>
            </>)}
          </dl>
        </CardBody>
      </Card>

      <Card>
        <CardHeader><CardTitle>Generation options</CardTitle></CardHeader>
        <CardBody className="space-y-2">
          <label className="flex items-center gap-2">
            <Checkbox
              checked={includeSoleSource}
              onChange={(e) => setIncludeSoleSource(e.target.checked)}
              aria-label="Include sole source justification"
            />
            <span className="text-sm text-gray-700">Include sole source justification</span>
          </label>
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
        onNext={() => onGenerate({ include_sole_source: includeSoleSource, convert_to_pdf: convertToPdf })}
        nextLabel="Generate"
        isSubmitting={isSubmitting}
      />
    </div>
  );
}
