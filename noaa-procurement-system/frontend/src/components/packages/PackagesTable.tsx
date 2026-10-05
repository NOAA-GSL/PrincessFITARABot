import { Link } from 'react-router';
import { Download, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Spinner } from '@/components/ui/Spinner';
import { PackageStatusBadge, PriceBasisBadge } from '@/components/ui/Badge';
import { formatCurrency, formatDate } from '@/lib/format';
import type { PackageResponse } from '@/types';

interface Props {
  packages: PackageResponse[];
  onDownload: (pkg: PackageResponse) => void;
  onDelete?: (pkg: PackageResponse) => void;
  deletingIds?: Set<string>;
}

function isDownloadable(status: PackageResponse['status']): boolean {
  return status === 'completed' || status === 'validated';
}

export function PackagesTable({ packages, onDownload, onDelete, deletingIds }: Props) {
  return (
    <table className="min-w-full divide-y divide-gray-200">
      <thead>
        <tr>
          <Th>Requisition #</Th>
          <Th>Procurement</Th>
          <Th>Vendor</Th>
          <Th>Total</Th>
          <Th>Status</Th>
          <Th>Created</Th>
          <Th className="text-right">Actions</Th>
        </tr>
      </thead>
      <tbody className="divide-y divide-gray-100">
        {packages.map((p) => {
          const isDeleting = deletingIds?.has(p.id) ?? false;
          return (
            <tr key={p.id} className="hover:bg-gray-50">
              <Td className="font-medium text-noaa-blue">{p.requisition_number}</Td>
              <Td>{p.procurement_name}</Td>
              <Td className="text-gray-600">{p.vendor_name ?? '—'}</Td>
              <Td className="text-gray-600">
                <div className="flex flex-col items-start gap-1">
                  {formatCurrency(p.total_amount)}
                  <PriceBasisBadge basis={p.price_basis} />
                </div>
              </Td>
              <Td><PackageStatusBadge status={p.status} /></Td>
              <Td className="text-gray-500">{formatDate(p.created_at)}</Td>
              <Td className="text-right whitespace-nowrap">
                <Link to={`/packages/${p.id}`} className="text-sm text-noaa-blue hover:underline mr-3">View</Link>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={!isDownloadable(p.status)}
                  onClick={() => onDownload(p)}
                >
                  <Download className="h-3 w-3 mr-1" />
                  Download
                </Button>
                {onDelete && (
                  <button
                    type="button"
                    aria-label="Delete package"
                    className="ml-3 text-gray-400 hover:text-red-600 disabled:opacity-50 disabled:cursor-not-allowed align-middle"
                    disabled={isDeleting}
                    onClick={() => onDelete(p)}
                  >
                    {isDeleting ? <Spinner className="h-4 w-4" /> : <Trash2 className="h-4 w-4" />}
                  </button>
                )}
              </Td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function Th({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return (
    <th className={`px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase ${className}`}>
      {children}
    </th>
  );
}

function Td({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return <td className={`px-3 py-2 text-sm text-gray-900 ${className}`}>{children}</td>;
}
