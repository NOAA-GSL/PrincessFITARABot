import { Link, useNavigate, useParams, useLocation } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { useIntake, useCreateIntake, useUpdateIntake } from '@/hooks/useIntake';
import { StepIndicator } from '@/components/wizard/StepIndicator';
import { IntakeForm, IntakeFormValues } from '@/components/wizard/IntakeForm';
import { ComplianceForm, ComplianceFormValues } from '@/components/wizard/ComplianceForm';
import { QuotesStep } from '@/components/wizard/QuotesStep';
import { GenerateStep } from '@/components/wizard/GenerateStep';
import { Spinner } from '@/components/ui/Spinner';
import { packagesApi } from '@/api/packages';
import { intakeApi } from '@/api/intake';
import { toast } from '@/lib/toast';
import { currentStepToUrl } from '@/lib/resume';

function stepFromPath(pathname: string): 1 | 2 | 3 | 4 {
  if (pathname.endsWith('/compliance')) return 2;
  if (pathname.endsWith('/quotes')) return 3;
  if (pathname.endsWith('/generate')) return 4;
  return 1;
}

export default function NewProcurement() {
  const { intakeId } = useParams<{ intakeId?: string }>();
  const location = useLocation();
  const navigate = useNavigate();
  const step = stepFromPath(location.pathname);

  const intakeQuery = useIntake(intakeId);
  const createIntake = useCreateIntake();
  const updateIntake = useUpdateIntake(intakeId ?? '');

  if (intakeId && intakeQuery.isLoading) {
    return <div className="flex justify-center py-12"><Spinner /></div>;
  }
  if (intakeId && intakeQuery.error) {
    return <div className="text-sm text-red-700">Couldn't load intake. Refresh to retry.</div>;
  }

  const intake = intakeQuery.data;

  async function handleStep1Submit(values: IntakeFormValues) {
    const { requisition_number, procurement_name, contract_type, requirement_type, ...rest } = values;
    try {
      let id = intakeId;
      if (!id) {
        const created = await createIntake.mutateAsync({
          requisition_number, procurement_name, contract_type, requirement_type,
        });
        id = created.id;
      }
      // Update with optional fields + advance step. Call intakeApi directly because the
      // useUpdateIntake hook is bound to the URL intakeId, which may not exist yet on a fresh create.
      await intakeApi.update(id, {
        ...rest,
        requisition_number, procurement_name, contract_type, requirement_type,
        current_step: 2,
      });
      navigate(`/new/${id}/compliance`);
    } catch {
      // mutation onError handles toast
    }
  }

  async function handleStep2Submit(values: ComplianceFormValues) {
    if (!intakeId) return;
    await updateIntake.mutateAsync({ ...values, current_step: 3 });
    navigate(`/new/${intakeId}/quotes`);
  }

  async function handleStep3QuoteSelected(quoteId: string) {
    if (!intakeId) return;
    await updateIntake.mutateAsync({ quote_id: quoteId, current_step: 4 });
    navigate(`/new/${intakeId}/generate`);
  }

  async function handleStep4Generate(flags: { include_sole_source: boolean; convert_to_pdf: boolean }) {
    if (!intakeId) return;
    try {
      const pkg = await packagesApi.generate({ intake_id: intakeId, ...flags });
      toast.success('Generation started');
      navigate(`/packages/${pkg.id}`);
    } catch {
      // toast already
    }
  }

  return (
    <div className="space-y-6">
      <Link to="/" className="inline-flex items-center text-sm text-noaa-blue hover:underline">
        <ArrowLeft className="h-4 w-4 mr-1" /> Back to dashboard
      </Link>
      <StepIndicator currentStep={step} />

      {step === 1 && (
        <IntakeForm
          onSubmit={handleStep1Submit}
          initial={intake?.data}
          isSubmitting={createIntake.isPending || updateIntake.isPending}
        />
      )}
      {step === 2 && (
        <ComplianceForm
          onSubmit={handleStep2Submit}
          onBack={() => navigate(currentStepToUrl(intakeId!, 1))}
          initial={intake?.data}
          isSubmitting={updateIntake.isPending}
        />
      )}
      {step === 3 && (
        <QuotesStep
          intakeId={intakeId!}
          selectedQuoteId={intake?.data.quote_id ?? null}
          onQuoteSelected={handleStep3QuoteSelected}
          onBack={() => navigate(currentStepToUrl(intakeId!, 2))}
        />
      )}
      {step === 4 && intake && (
        <GenerateStep
          intake={intake.data}
          onBack={() => navigate(currentStepToUrl(intakeId!, 3))}
          onGenerate={handleStep4Generate}
          isSubmitting={false}
        />
      )}
    </div>
  );
}
