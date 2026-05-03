// src/components/packages/ValidationCard.tsx
import { CheckCircle2, AlertTriangle, XCircle } from 'lucide-react';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import type { PackageResponse } from '@/types';

interface Props {
  pkg: Pick<PackageResponse, 'validation_passed' | 'validation_issues' | 'validation_warnings'>;
}

export function ValidationCard({ pkg }: Props) {
  const hasIssues = pkg.validation_issues.length > 0;
  const hasWarnings = pkg.validation_warnings.length > 0;
  const hasPassed = pkg.validation_passed === true && !hasIssues && !hasWarnings;
  const hasAnything = pkg.validation_passed !== null && pkg.validation_passed !== undefined || hasIssues || hasWarnings;

  if (!hasAnything) return null;

  return (
    <Card>
      <CardHeader><CardTitle>Validation</CardTitle></CardHeader>
      <CardBody className="space-y-3">
        {hasPassed && (
          <div className="flex items-center gap-2 text-sm text-green-700">
            <CheckCircle2 className="h-4 w-4" />
            All validation checks passed.
          </div>
        )}
        {hasIssues && (
          <div className="text-sm">
            <div className="flex items-center gap-2 text-red-700 font-medium mb-1">
              <XCircle className="h-4 w-4" />
              Issues
            </div>
            <ul className="list-disc list-inside text-gray-700 space-y-1">
              {pkg.validation_issues.map((m, i) => <li key={i}>{m}</li>)}
            </ul>
          </div>
        )}
        {hasWarnings && (
          <div className="text-sm">
            <div className="flex items-center gap-2 text-amber-700 font-medium mb-1">
              <AlertTriangle className="h-4 w-4" />
              Warnings
            </div>
            <ul className="list-disc list-inside text-gray-700 space-y-1">
              {pkg.validation_warnings.map((m, i) => <li key={i}>{m}</li>)}
            </ul>
          </div>
        )}
      </CardBody>
    </Card>
  );
}
