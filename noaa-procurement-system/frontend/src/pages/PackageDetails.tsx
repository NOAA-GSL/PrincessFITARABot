import { useEffect, useRef } from 'react';
import { isAxiosError } from 'axios';
import { useParams, Link } from 'react-router';
import { ArrowLeft } from 'lucide-react';
import { usePackage, useGeneratePackage, isUnderWay } from '@/hooks/usePackages';
import { useIntake } from '@/hooks/useIntake';
import { packagesApi } from '@/api/packages';
import { Card, CardBody } from '@/components/ui/Card';
import { Spinner } from '@/components/ui/Spinner';
import { PackageHeaderCard } from '@/components/packages/PackageHeaderCard';
import { IntakeSummaryCard } from '@/components/packages/IntakeSummaryCard';
import { ChecklistCard } from '@/components/packages/ChecklistCard';
import { DocumentsTable } from '@/components/packages/DocumentsTable';
import { ValidationCard } from '@/components/packages/ValidationCard';
import { PackageFailedCard } from '@/components/packages/PackageFailedCard';
import { toast } from '@/lib/toast';
import type { GeneratedDocument } from '@/types';

export default function PackageDetails() {
  const { id } = useParams<{ id: string }>();
  const pkgQuery = usePackage(id);
  const intakeQuery = useIntake(pkgQuery.data?.intake_id);
  const generate = useGeneratePackage();

  // Toast when a generation that was running has ended with a package to show.
  // A package generated again stays "completed" throughout, so the status
  // alone does not tell; and one whose new generation failed is not a success.
  const wasUnderWayRef = useRef<boolean | null>(null);
  const underWay = pkgQuery.data ? isUnderWay(pkgQuery.data) : null;
  const status = pkgQuery.data?.status;
  const lastAttemptFailed = pkgQuery.data?.last_attempt_failed === true;
  useEffect(() => {
    if (underWay === null) return;
    const done = status === 'completed' || status === 'validated';
    if (wasUnderWayRef.current && !underWay && done && !lastAttemptFailed) {
      toast.success('Package generation complete');
    }
    wasUnderWayRef.current = underWay;
  }, [underWay, status, lastAttemptFailed]);

  if (pkgQuery.isLoading) {
    return <div className="flex justify-center py-12"><Spinner /></div>;
  }
  // Only a failed first load blocks the page. A failed refetch (every tick on
  // the checklist starts one) keeps showing what is already loaded.
  if (!pkgQuery.data) {
    return (
      <Card><CardBody>
        <p className="text-sm text-red-700">Couldn't load package.</p>
        <Link to="/packages" className="mt-2 inline-flex items-center text-sm text-noaa-blue">
          <ArrowLeft className="h-4 w-4 mr-1" /> Back to packages
        </Link>
      </CardBody></Card>
    );
  }

  const pkg = pkgQuery.data;

  async function handleDownloadAll() {
    try {
      await packagesApi.downloadAndSave(pkg.id, `${pkg.requisition_number}.zip`);
    } catch {
      toast.error('Download failed');
    }
  }

  async function handleDownloadDoc(doc: GeneratedDocument) {
    try {
      await packagesApi.downloadDocument(doc.download_url, doc.filename);
    } catch {
      toast.error('Download failed');
    }
  }

  // The checklist knows a document only by its URL.
  function handleDownloadChecklistDoc(url: string) {
    const doc = pkg.documents.find((d) => d.download_url === url);
    if (doc) handleDownloadDoc(doc);
    else toast.error('Download failed');
  }

  async function handleRetry() {
    if (!pkg) return;
    await generate.mutateAsync({ intake_id: pkg.intake_id });
  }

  const isGenerating = pkg.status === 'pending' || pkg.status === 'generating';
  // Only a 404 says the intake is gone; any other failed read may be a blip.
  const intakeDeleted = isAxiosError(intakeQuery.error) && intakeQuery.error.response?.status === 404;

  return (
    <div className="space-y-4">
      <Link to="/packages" className="inline-flex items-center text-sm text-noaa-blue hover:underline">
        <ArrowLeft className="h-4 w-4 mr-1" /> All packages
      </Link>

      <PackageHeaderCard pkg={pkg} onDownloadAll={handleDownloadAll} />

      {intakeQuery.data?.data.return_url && !isGenerating && pkg.status !== 'failed' && (
        <Card><CardBody>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-gray-700">
              This package belongs to a purchase request. When it looks right, go back to the request to submit it.
            </p>
            <a
              href={intakeQuery.data.data.return_url}
              className="inline-flex items-center rounded-md bg-noaa-blue px-4 py-2 text-sm font-semibold text-white hover:opacity-90"
            >
              Back to my request
            </a>
          </div>
        </CardBody></Card>
      )}

      <IntakeSummaryCard
        intakeId={pkg.intake_id}
        intake={intakeQuery.data?.data}
        isLoading={intakeQuery.isLoading}
        pkg={pkg}
      />

      {pkg.status === 'failed' && (
        <PackageFailedCard
          errorMessage={null}
          onRetry={handleRetry}
          isRetrying={generate.isPending}
        />
      )}

      {pkg.regenerating && !isGenerating && (
        <Card><CardBody>
          <div className="flex items-center gap-3" role="status">
            <Spinner />
            <p className="text-sm text-gray-700">
              This package is being generated again. The documents below are from the earlier generation and stay
              available until the new ones replace them.
            </p>
          </div>
        </CardBody></Card>
      )}

      {pkg.last_attempt_failed && !pkg.regenerating && !isGenerating && pkg.status !== 'failed' && (
        <PackageFailedCard
          errorMessage="Generating this package again did not finish. The documents below are from the earlier generation, which is unchanged. You can retry."
          onRetry={handleRetry}
          isRetrying={generate.isPending}
        />
      )}

      {pkg.status !== 'failed' && (
        <>
          <ChecklistCard
            intakeId={pkg.intake_id}
            checklist={pkg.checklist}
            canTick={!intakeDeleted}
            onDownload={handleDownloadChecklistDoc}
          />
          <DocumentsTable
            documents={pkg.documents}
            isGenerating={isGenerating}
            onDownload={handleDownloadDoc}
          />
        </>
      )}

      <ValidationCard pkg={pkg} />
    </div>
  );
}
