// src/components/packages/PackageHeaderCard.tsx
import { Download } from 'lucide-react';
import { Card, CardBody } from '@/components/ui/Card';
import { PackageStatusBadge, PriceBasisBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import type { PackageResponse } from '@/types';

interface Props {
  pkg: PackageResponse;
  onDownloadAll: () => void;
}

export function PackageHeaderCard({ pkg, onDownloadAll }: Props) {
  const downloadable = pkg.status === 'completed' || pkg.status === 'validated';
  return (
    <Card>
      <CardBody className="flex items-start justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-bold text-gray-900">{pkg.procurement_name}</h1>
            <PackageStatusBadge status={pkg.status} />
            <PriceBasisBadge basis={pkg.price_basis} />
          </div>
          <p className="mt-1 text-sm text-gray-500">Requisition #{pkg.requisition_number}</p>
        </div>
        <Button onClick={onDownloadAll} disabled={!downloadable}>
          <Download className="h-4 w-4 mr-2" />
          Download all (zip)
        </Button>
      </CardBody>
    </Card>
  );
}
