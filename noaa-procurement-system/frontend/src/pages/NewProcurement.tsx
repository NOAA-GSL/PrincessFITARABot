import { isAxiosError } from 'axios';
import { Link, Navigate, useNavigate, useParams, useLocation } from 'react-router';
import { ArrowLeft } from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import {
  useIntake, useCreateIntake, useUpdateIntake, intakeKey, checklistPreviewKey,
} from '@/hooks/useIntake';
import { intakesKey } from '@/hooks/useIntakes';
import { useEstimate, useEstimateMutations } from '@/hooks/useEstimate';
import { useEffectivePriceBasis } from '@/hooks/usePriceBasis';
import { useQuote } from '@/hooks/useQuotes';
import { quoteHasPrices } from '@/lib/priceBasis';
import { reportMutationError } from '@/lib/queryClient';
import { StepIndicator } from '@/components/wizard/StepIndicator';
import { IntakeForm, IntakeFormEdited, IntakeFormValues } from '@/components/wizard/IntakeForm';
import { ComplianceForm, ComplianceFormValues } from '@/components/wizard/ComplianceForm';
import { ItemsStep } from '@/components/wizard/ItemsStep';
import { EstimateStep } from '@/components/wizard/EstimateStep';
import { GenerateStep } from '@/components/wizard/GenerateStep';
import { Spinner } from '@/components/ui/Spinner';
import { Button } from '@/components/ui/Button';
import { packagesApi } from '@/api/packages';
import { intakeApi } from '@/api/intake';
import { SourcingSection } from '@/components/sourcing/SourcingSection';
import { toast } from '@/lib/toast';
import { currentStepToUrl } from '@/lib/resume';

type Step = 1 | 2 | 3 | 4 | 5;

function stepFromPath(pathname: string): Step {
  if (pathname.endsWith('/items')) return 2;
  if (pathname.endsWith('/estimate')) return 3;
  if (pathname.endsWith('/compliance')) return 4;
  if (pathname.endsWith('/generate')) return 5;
  return 1;
}

export default function NewProcurement() {
  const { intakeId } = useParams<{ intakeId?: string }>();
  const location = useLocation();
  const navigate = useNavigate();
  const step = stepFromPath(location.pathname);

  const qc = useQueryClient();
  const intakeQuery = useIntake(intakeId);
  const estimateQuery = useEstimate(intakeId);
  const createIntake = useCreateIntake();
  const updateIntake = useUpdateIntake(intakeId ?? '');
  const estimateMutations = useEstimateMutations(intakeId ?? '');
  // An opted-out intake is priced from its quote, so the estimate need not be ready,
  // as long as the quote has prices.
  const priceBasis = useEffectivePriceBasis(intakeQuery.data?.data);
  const quoteQuery = useQuote(intakeQuery.data?.data.quote_id ?? undefined);

  if (intakeId && (intakeQuery.isPending || estimateQuery.isPending)) {
    return <div className="flex justify-center py-12"><Spinner /></div>;
  }
  // Only a failed first load blocks the page. A failed background refetch keeps
  // showing what is already loaded rather than discarding the user's work.
  if (intakeId && intakeQuery.error && !intakeQuery.data) {
    return <div className="text-sm text-red-700">Couldn't load intake. Refresh to retry.</div>;
  }
  // `null` means the intake has no estimate; `undefined` means we could not find
  // out. Never treat the second as the first: the Items step would then offer to
  // seed a new estimate over one that exists.
  if (intakeId && step > 1 && estimateQuery.data === undefined) {
    return (
      <div className="flex items-center gap-3 text-sm text-red-700" role="alert">
        Couldn't load the cost estimate.
        <Button variant="secondary" size="sm" onClick={() => estimateQuery.refetch()}>Retry</Button>
      </div>
    );
  }

  const intake = intakeQuery.data;
  const estimate = estimateQuery.data ?? null;

  // Every step after Items works from the estimate. Without one (including
  // drafts saved before estimates existed) send the user back to Items.
  if (intakeId && step > 2 && !estimate) {
    return <Navigate to={currentStepToUrl(intakeId, 2)} replace />;
  }

  async function handleIntakeSubmit(values: IntakeFormValues, edited: IntakeFormEdited) {
    const {
      requisition_number, procurement_name, purpose, contract_type, requirement_kind, requirement_kind_reason, ...rest
    } = values;
    // The workflow app writes the name and the purpose of an intake it made, for
    // as long as nobody has changed them here. A save that sent them back as the
    // page loaded them would undo a title that came since, and would read as a
    // change made by hand. So they go with the save of an intake that is there
    // only when they were changed on this page; a new intake is sent both.
    const isNew = !intakeId;
    try {
      let id = intakeId;
      if (!id) {
        // A kind sent here is stored as the person's choice, so only a kind
        // they picked goes with the create; otherwise the backend suggests one
        // from the title and the update below carries the form's suggestion.
        const created = await createIntake.mutateAsync({
          requisition_number, procurement_name, contract_type,
          ...(requirement_kind_reason === null ? { requirement_kind } : {}),
        });
        id = created.id;
      }
      // Update with optional fields + advance step. Call intakeApi directly because the
      // useUpdateIntake hook is bound to the URL intakeId, which may not exist yet on a fresh create.
      // The kind and its reason travel together: the backend sets the reason to
      // whatever this update carries (null = the person chose).
      const updated = await intakeApi.update(id, {
        ...rest,
        requisition_number, contract_type, requirement_kind, requirement_kind_reason,
        ...(isNew || edited.procurement_name ? { procurement_name } : {}),
        ...(isNew || edited.purpose ? { purpose } : {}),
        current_step: 2,
      }).catch((err: unknown) => {
        // A direct call never reaches the mutation cache's onError.
        reportMutationError(err);
        throw err;
      });
      // What useUpdateIntake does on success: later steps read the intake from
      // the cache, and the intakes list and the checklist preview follow the
      // saved intake.
      qc.setQueryData(intakeKey(id), updated);
      qc.invalidateQueries({ queryKey: intakesKey });
      qc.invalidateQueries({ queryKey: checklistPreviewKey(id) });
      navigate(currentStepToUrl(id, 2));
    } catch {
      // Already reported: the create by its mutation's onError, the update above.
    }
  }

  async function goToEstimate(extra: { quote_id?: string } = {}) {
    if (!intakeId) return;
    await updateIntake.mutateAsync({ ...extra, current_step: 3 });
    navigate(currentStepToUrl(intakeId, 3));
  }

  async function handleQuoteSelected(quoteId: string) {
    const alreadySeeded = estimate?.seeded_from_quote_id === quoteId;
    if (estimate && !alreadySeeded && estimate.lines.length > 0 && !window.confirm(
      'Replace the current estimate lines with the items from this quote? Sources already entered will be discarded.',
    )) return;
    try {
      if (!alreadySeeded) {
        await estimateMutations.seed.mutateAsync({ quote_id: quoteId, replace: true });
      }
      await goToEstimate({ quote_id: quoteId });
    } catch {
      // mutation onError handles toast
    }
  }

  async function handleEnterByHand() {
    try {
      if (!estimate) await estimateMutations.seed.mutateAsync({ replace: false });
      await goToEstimate();
    } catch {
      // mutation onError handles toast
    }
  }

  async function handleItemsNext() {
    try {
      await goToEstimate();
    } catch {
      // mutation onError handles toast
    }
  }

  async function handleEstimateNext() {
    if (!intakeId) return;
    try {
      await updateIntake.mutateAsync({ current_step: 4 });
      navigate(currentStepToUrl(intakeId, 4));
    } catch {
      // mutation onError handles toast
    }
  }

  async function handleComplianceSubmit(values: ComplianceFormValues) {
    if (!intakeId) return;
    try {
      await updateIntake.mutateAsync({ ...values, current_step: 5 });
      navigate(currentStepToUrl(intakeId, 5));
    } catch {
      // mutation onError handles toast
    }
  }

  async function handleGenerate(flags: { convert_to_pdf: boolean }) {
    if (!intakeId) return;
    try {
      const pkg = await packagesApi.generate({ intake_id: intakeId, ...flags });
      toast.success('Generation started');
      navigate(`/packages/${pkg.id}`);
    } catch (err) {
      // 409 means the estimate is missing or not ready.
      if (isAxiosError(err) && err.response?.status === 409) {
        toast.error(err.response.data?.detail ?? 'The cost estimate is not ready.');
        // What we have cached said otherwise, so reload it.
        estimateQuery.refetch();
        navigate(currentStepToUrl(intakeId, 3));
      } else {
        toast.error('Generation failed. Please try again.');
      }
    }
  }

  const stepBusy = updateIntake.isPending || estimateMutations.seed.isPending;

  return (
    <div className="space-y-6">
      <Link to="/" className="inline-flex items-center text-sm text-noaa-blue hover:underline">
        <ArrowLeft className="h-4 w-4 mr-1" /> Back to dashboard
      </Link>
      <StepIndicator currentStep={step} />

      {step === 1 && (
        <IntakeForm
          onSubmit={handleIntakeSubmit}
          initial={intake?.data}
          isSubmitting={createIntake.isPending || updateIntake.isPending}
        />
      )}
      {step === 2 && intake && (
        <ItemsStep
          intakeId={intakeId!}
          intake={intake.data}
          selectedQuoteId={intake.data.quote_id ?? null}
          hasEstimate={!!estimate}
          onQuoteSelected={handleQuoteSelected}
          onEnterByHand={handleEnterByHand}
          onNext={handleItemsNext}
          onBack={() => navigate(currentStepToUrl(intakeId!, 1))}
          isSubmitting={stepBusy}
        />
      )}
      {step === 3 && estimate && intake && (
        <EstimateStep
          intakeId={intakeId!}
          quoteId={intake.data.quote_id ?? null}
          intake={intake.data}
          ready={estimate.ready || (priceBasis === 'vendor_quote' && quoteHasPrices(quoteQuery.data?.extracted_data))}
          onNext={handleEstimateNext}
          onBack={() => navigate(currentStepToUrl(intakeId!, 2))}
          isSubmitting={updateIntake.isPending}
        />
      )}
      {step === 4 && intake && (
        <div className="space-y-6">
          <SourcingSection intakeId={intakeId!} intake={intake.data} />
          <ComplianceForm
            onSubmit={handleComplianceSubmit}
            onBack={() => navigate(currentStepToUrl(intakeId!, 3))}
            initial={intake.data}
            isSubmitting={updateIntake.isPending}
          />
        </div>
      )}
      {step === 5 && intake && (
        <GenerateStep
          intakeId={intakeId!}
          intake={intake.data}
          onBack={() => navigate(currentStepToUrl(intakeId!, 4))}
          onGenerate={handleGenerate}
          isSubmitting={false}
        />
      )}
    </div>
  );
}
