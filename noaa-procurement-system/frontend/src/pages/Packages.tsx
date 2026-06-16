import { useState, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { Package as PackageIcon } from 'lucide-react';
import { usePackages, useDeletePackage } from '@/hooks/usePackages';
import { packagesApi } from '@/api/packages';
import { Card, CardBody } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { SplitButton } from '@/components/ui/SplitButton';
import { EmptyState } from '@/components/ui/EmptyState';
import { StatusFilterChips } from '@/components/packages/StatusFilterChips';
import { PackagesTable } from '@/components/packages/PackagesTable';
import { toast } from '@/lib/toast';
import type { PackageResponse, PackageStatus } from '@/types';

function ErrorCard({ message }: { message: string }) {
  return <Card><CardBody><p className="text-sm text-red-700">{message}</p></CardBody></Card>;
}

function TableSkeleton() {
  return (
    <div className="space-y-2">
      {[0, 1, 2].map((i) => <Skeleton key={i} className="h-12 w-full" />)}
    </div>
  );
}

export default function Packages() {
  const navigate = useNavigate();
  const { data, isLoading, error } = usePackages();
  const [filter, setFilter] = useState<Set<PackageStatus>>(new Set());
  const deletePackage = useDeletePackage();
  const [deletingIds, setDeletingIds] = useState<Set<string>>(new Set());

  const packages = useMemo<PackageResponse[]>(() => data ?? [], [data]);
  const visible = useMemo(() => {
    const filtered = filter.size === 0 ? packages : packages.filter((p) => filter.has(p.status));
    return [...filtered].sort((a, b) => b.created_at.localeCompare(a.created_at));
  }, [packages, filter]);

  async function handleDownload(pkg: PackageResponse) {
    try {
      await packagesApi.downloadAndSave(pkg.id, `${pkg.requisition_number}.zip`);
    } catch {
      toast.error('Download failed');
    }
  }

  async function handleDelete(pkg: PackageResponse) {
    if (!window.confirm('Delete this completed package? The generated files will be removed. This cannot be undone.')) return;
    setDeletingIds((prev) => new Set(prev).add(pkg.id));
    try {
      await deletePackage.mutateAsync(pkg.id);
      toast.success('Package deleted');
    } finally {
      setDeletingIds((prev) => {
        const next = new Set(prev);
        next.delete(pkg.id);
        return next;
      });
    }
  }

  if (error) return <ErrorCard message="Couldn't load packages. Refresh to retry." />;

  if (!isLoading && packages.length === 0) {
    return (
      <EmptyState
        icon={<PackageIcon className="h-10 w-10" />}
        title="No packages generated yet"
        description="Start a procurement to generate your first package."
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
        <h1 className="text-2xl font-bold text-gray-900">Packages</h1>
        <SplitButton
          primary={{ label: '+ Quick start', onClick: () => navigate('/quick-start') }}
          items={[{ label: 'Full wizard', onClick: () => navigate('/new') }]}
        />
      </div>

      <StatusFilterChips selected={filter} onChange={setFilter} />

      <Card>
        <CardBody>
          {isLoading ? <TableSkeleton /> : (
            <PackagesTable
              packages={visible}
              onDownload={handleDownload}
              onDelete={handleDelete}
              deletingIds={deletingIds}
            />
          )}
        </CardBody>
      </Card>
    </div>
  );
}
