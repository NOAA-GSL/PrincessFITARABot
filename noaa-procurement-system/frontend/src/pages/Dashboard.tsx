import { useNavigate } from 'react-router-dom';
import { Inbox } from 'lucide-react';
import { useIntakes } from '@/hooks/useIntakes';
import { usePackages } from '@/hooks/usePackages';
import { SplitButton } from '@/components/ui/SplitButton';
import { Card, CardHeader, CardTitle, CardBody } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { EmptyState } from '@/components/ui/EmptyState';
import { PackageStatusBadge, IntakeStatusBadge } from '@/components/ui/Badge';
import { formatCurrency, formatDate } from '@/lib/format';
import { currentStepToUrl } from '@/lib/resume';
import type { IntakeResponse, PackageResponse } from '@/types';

function ErrorCard({ message }: { message: string }) {
  return (
    <Card>
      <CardBody>
        <p className="text-sm text-red-700">{message}</p>
      </CardBody>
    </Card>
  );
}

function TableSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div className="space-y-2">
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton key={i} className="h-12 w-full" />
      ))}
    </div>
  );
}

export default function Dashboard() {
  const navigate = useNavigate();
  const intakesQuery = useIntakes();
  const packagesQuery = usePackages();

  const intakes: IntakeResponse[] = intakesQuery.data ?? [];
  const packages: PackageResponse[] = packagesQuery.data ?? [];

  // Map intake_id → completed package (if any)
  const completedByIntake = new Map<string, PackageResponse>();
  for (const pkg of packages) {
    if (pkg.status === 'completed' || pkg.status === 'validated') {
      completedByIntake.set(pkg.intake_id, pkg);
    }
  }

  const inProgress = intakes.filter((i) => !completedByIntake.has(i.id));
  const completed = intakes
    .filter((i) => completedByIntake.has(i.id))
    .map((i) => ({ intake: i, pkg: completedByIntake.get(i.id)! }));

  const isLoading = intakesQuery.isLoading || packagesQuery.isLoading;
  const error = intakesQuery.error || packagesQuery.error;

  if (error) {
    return <ErrorCard message="Couldn't load procurements. Refresh to retry." />;
  }

  if (!isLoading && intakes.length === 0) {
    return (
      <EmptyState
        icon={<Inbox className="h-10 w-10" />}
        title="No procurements yet"
        description="Start a new procurement to generate your first package."
        action={
          <SplitButton
            primary={{ label: '+ Quick start', onClick: () => navigate('/quick-start') }}
            items={[{ label: 'Full wizard', onClick: () => navigate('/new') }]}
          />
        }
      />
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold text-gray-900">Dashboard</h1>
        <SplitButton
          primary={{ label: '+ Quick start', onClick: () => navigate('/quick-start') }}
          items={[{ label: 'Full wizard', onClick: () => navigate('/new') }]}
        />
      </div>

      <Card>
        <CardHeader>
          <CardTitle>In progress</CardTitle>
        </CardHeader>
        <CardBody>
          {isLoading ? (
            <TableSkeleton />
          ) : inProgress.length === 0 ? (
            <p className="text-sm text-gray-500">Nothing in progress.</p>
          ) : (
            <table className="min-w-full divide-y divide-gray-200">
              <thead>
                <tr>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">PR #</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Title</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Type</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Estimated</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Status</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Updated</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {inProgress.map((i) => (
                  <tr
                    key={i.id}
                    className="hover:bg-gray-50 cursor-pointer"
                    onClick={() => navigate(currentStepToUrl(i.id, i.data.current_step))}
                  >
                    <td className="px-3 py-2 text-sm font-medium text-noaa-blue">{i.requisition_number}</td>
                    <td className="px-3 py-2 text-sm text-gray-900">{i.procurement_name}</td>
                    <td className="px-3 py-2 text-sm text-gray-600">{i.data.contract_type} / {i.data.requirement_type}</td>
                    <td className="px-3 py-2 text-sm text-gray-600">{i.data.estimated_value ? `$${i.data.estimated_value}` : '—'}</td>
                    <td className="px-3 py-2 text-sm"><IntakeStatusBadge status={i.status} /></td>
                    <td className="px-3 py-2 text-sm text-gray-500">{formatDate(i.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Completed packages</CardTitle>
        </CardHeader>
        <CardBody>
          {isLoading ? (
            <TableSkeleton />
          ) : completed.length === 0 ? (
            <p className="text-sm text-gray-500">No completed packages yet.</p>
          ) : (
            <table className="min-w-full divide-y divide-gray-200">
              <thead>
                <tr>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">PR #</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Title</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Vendor</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Total</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Status</th>
                  <th className="px-3 py-2 text-left text-xs font-semibold text-gray-500 uppercase">Generated</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {completed.map(({ intake, pkg }) => (
                  <tr
                    key={pkg.id}
                    className="hover:bg-gray-50 cursor-pointer"
                    onClick={() => navigate(`/packages/${pkg.id}`)}
                  >
                    <td className="px-3 py-2 text-sm font-medium text-noaa-blue">{pkg.requisition_number}</td>
                    <td className="px-3 py-2 text-sm text-gray-900">{intake.procurement_name}</td>
                    <td className="px-3 py-2 text-sm text-gray-600">{pkg.vendor_name ?? '—'}</td>
                    <td className="px-3 py-2 text-sm text-gray-600">{formatCurrency(pkg.total_amount)}</td>
                    <td className="px-3 py-2 text-sm"><PackageStatusBadge status={pkg.status} /></td>
                    <td className="px-3 py-2 text-sm text-gray-500">{formatDate(pkg.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardBody>
      </Card>
    </div>
  );
}
