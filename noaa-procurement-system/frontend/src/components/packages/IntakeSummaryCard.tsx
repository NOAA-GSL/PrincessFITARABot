// src/components/packages/IntakeSummaryCard.tsx
import { Link } from 'react-router';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { REQUIREMENT_KIND_LABELS } from '@/lib/classify';
import { formatCurrency, formatEstimatedValue } from '@/lib/format';
import type { IntakeData, PackageResponse } from '@/types';

interface Props {
  intakeId: string;
  intake: IntakeData | undefined;
  isLoading: boolean;
  pkg: PackageResponse;
}

function YesNo({ value }: { value: boolean | null | undefined }) {
  if (value === true) return <span className="text-gray-900">Yes</span>;
  if (value === false) return <span className="text-gray-500">No</span>;
  return <span className="text-gray-400">—</span>;
}

export function IntakeSummaryCard({ intakeId, intake, isLoading, pkg }: Props) {
  return (
    <Card>
      <CardHeader className="flex items-center justify-between">
        <CardTitle>Intake summary</CardTitle>
        <Link to={`/new/${intakeId}/generate`} className="text-sm text-noaa-blue hover:underline">
          View full intake
        </Link>
      </CardHeader>
      <CardBody>
        {isLoading || !intake ? (
          <Skeleton className="h-24 w-full" />
        ) : (
          <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
            <dt className="text-gray-500">Requisition #</dt>
            <dd className="text-gray-900 font-medium">{intake.requisition_number}</dd>

            <dt className="text-gray-500">Contract / Requirement</dt>
            <dd className="text-gray-900">{intake.contract_type} / {REQUIREMENT_KIND_LABELS[intake.requirement_kind] ?? '—'}</dd>

            <dt className="text-gray-500">Estimated value</dt>
            <dd className="text-gray-900">{formatEstimatedValue(intake.estimated_value)}</dd>

            <dt className="text-gray-500">Vendor</dt>
            <dd className="text-gray-900">{pkg.vendor_name ?? '—'}</dd>

            <dt className="text-gray-500">Total at generation</dt>
            <dd className="text-gray-900">{formatCurrency(pkg.total_amount)}</dd>

            <dt className="text-gray-500">Section 508</dt>
            <dd><YesNo value={intake.section_508_applicable} /></dd>

            <dt className="text-gray-500">Sole source</dt>
            <dd><YesNo value={intake.is_sole_source} /></dd>

            <dt className="text-gray-500">FISMA ID</dt>
            <dd className="text-gray-900">{intake.fisma_id || '—'}</dd>
          </dl>
        )}
      </CardBody>
    </Card>
  );
}
