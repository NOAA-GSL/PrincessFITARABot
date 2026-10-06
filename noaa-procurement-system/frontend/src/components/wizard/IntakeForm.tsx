import { useEffect, useState } from 'react';
import { useForm } from 'react-hook-form';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { Textarea } from '@/components/ui/Textarea';
import { FormField } from '@/components/ui/FormField';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { WizardNav } from './WizardNav';
import { NOAALINK_CATEGORIES } from '@/lib/deriveIntake';
import { suggestRequirementKind } from '@/lib/classify';
import type { IntakeData, ContractType, RequirementKind } from '@/types';

export interface IntakeFormValues {
  requisition_number: string;
  procurement_name: string;
  contract_type: ContractType;
  requirement_kind: RequirementKind;
  /** null when the person chose the kind; the suggestion's reason otherwise. */
  requirement_kind_reason: string | null;
  contact_name?: string;
  contact_phone?: string;
  contact_email?: string;
  office?: string;
  field_delegate?: string;
  base_year_start?: string;
  base_year_end?: string;
  no_period_of_performance?: boolean;
  noaalink_categories?: string[];
  option_years?: number;
  delivery_schedule?: string;
  time_constraint?: string;
  purpose?: string;
  background?: string;
}

interface IntakeFormProps {
  onSubmit: (values: IntakeFormValues) => void | Promise<void>;
  initial?: Partial<IntakeData>;
  isSubmitting?: boolean;
}

export function IntakeForm({ onSubmit, initial, isSubmitting }: IntakeFormProps) {
  // A stored kind is settled: no live re-suggestion for an existing intake.
  const isNew = !initial?.requirement_kind;
  const [userPicked, setUserPicked] = useState(false);

  const { register, handleSubmit, watch, setValue, formState: { errors } } = useForm<IntakeFormValues>({
    defaultValues: {
      requisition_number: initial?.requisition_number ?? '',
      procurement_name: initial?.procurement_name ?? '',
      contract_type: (initial?.contract_type as ContractType | undefined) ?? 'FFP',
      requirement_kind: initial?.requirement_kind ?? suggestRequirementKind(initial?.procurement_name ?? '').kind,
      requirement_kind_reason: initial?.requirement_kind_reason ?? null,
      contact_name: initial?.contact_name ?? '',
      contact_phone: initial?.contact_phone ?? '',
      contact_email: initial?.contact_email ?? '',
      office: initial?.office ?? '',
      field_delegate: initial?.field_delegate ?? '',
      base_year_start: initial?.base_year_start ?? '',
      base_year_end: initial?.base_year_end ?? '',
      no_period_of_performance: initial?.no_period_of_performance ?? false,
      noaalink_categories: initial?.noaalink_categories ?? [],
      option_years: initial?.option_years ?? 0,
      delivery_schedule: initial?.delivery_schedule ?? '',
      time_constraint: initial?.time_constraint ?? '',
      purpose: initial?.purpose ?? '',
      background: initial?.background ?? '',
    },
  });

  const title = watch('procurement_name');
  const kind = watch('requirement_kind');
  const noPop = watch('no_period_of_performance');
  const isService = kind === 'service';

  // Live suggestion from the title for a new intake, until the person picks.
  const liveSuggestion = suggestRequirementKind(title ?? '');
  useEffect(() => {
    if (isNew && !userPicked) setValue('requirement_kind', liveSuggestion.kind);
  }, [isNew, userPicked, liveSuggestion.kind, setValue]);

  const suggestionReason = userPicked
    ? null
    : isNew ? liveSuggestion.reason : (initial?.requirement_kind_reason ?? null);

  function submit(values: IntakeFormValues) {
    return onSubmit({ ...values, requirement_kind_reason: suggestionReason });
  }

  return (
    <form onSubmit={handleSubmit(submit)} className="space-y-6">
      <Card>
        <CardHeader><CardTitle>Procurement basics</CardTitle></CardHeader>
        <CardBody className="space-y-4">
          <FormField label="Requisition number" htmlFor="requisition_number" required error={errors.requisition_number?.message}>
            <Input id="requisition_number" hasError={!!errors.requisition_number}
              {...register('requisition_number', { required: 'Requisition number is required' })} />
          </FormField>
          <FormField label="Procurement name" htmlFor="procurement_name" required error={errors.procurement_name?.message}>
            <Input id="procurement_name" hasError={!!errors.procurement_name}
              {...register('procurement_name', { required: 'Procurement name is required' })} />
          </FormField>
          <div className="grid grid-cols-2 gap-4">
            <FormField label="Contract type" htmlFor="contract_type" required>
              <Select id="contract_type" {...register('contract_type')}>
                <option value="FFP">Firm Fixed Price (FFP)</option>
                <option value="CPFF">Cost Plus Fixed Fee (CPFF)</option>
                <option value="TM">Time and Materials (T&amp;M)</option>
              </Select>
            </FormField>
            <FormField label="Requirement kind" htmlFor="requirement_kind" required helpText={suggestionReason ?? undefined}>
              <Select id="requirement_kind" {...register('requirement_kind', { onChange: () => setUserPicked(true) })}>
                <option value="supply">Supply (goods delivered once)</option>
                <option value="service">Service (has a period of performance)</option>
              </Select>
            </FormField>
          </div>
        </CardBody>
      </Card>

      <Card>
        <CardHeader><CardTitle>Contact</CardTitle></CardHeader>
        <CardBody className="space-y-4">
          <div className="grid grid-cols-3 gap-4">
            <FormField label="Name" htmlFor="contact_name"><Input id="contact_name" {...register('contact_name')} /></FormField>
            <FormField label="Phone" htmlFor="contact_phone"><Input id="contact_phone" {...register('contact_phone')} /></FormField>
            <FormField label="Email" htmlFor="contact_email"><Input id="contact_email" type="email" {...register('contact_email')} /></FormField>
          </div>
          <div className="grid grid-cols-2 gap-4">
            <FormField label="Office" htmlFor="office"><Input id="office" {...register('office')} /></FormField>
            <FormField label="Field delegate" htmlFor="field_delegate"><Input id="field_delegate" {...register('field_delegate')} /></FormField>
          </div>
        </CardBody>
      </Card>

      <Card>
        <CardHeader><CardTitle>Period &amp; schedule</CardTitle></CardHeader>
        <CardBody className="space-y-4">
          {isService && (
            <>
              <label htmlFor="no_period_of_performance" className="flex items-center gap-2 text-sm font-medium text-gray-700">
                <input id="no_period_of_performance" type="checkbox" className="h-4 w-4 rounded border-gray-300"
                  {...register('no_period_of_performance')} />
                No Period of Performance (this service has none)
              </label>
              <div className="grid grid-cols-3 gap-4">
                <FormField label="Base year start" htmlFor="base_year_start" required={!noPop} error={errors.base_year_start?.message}>
                  <Input id="base_year_start" type="date" disabled={noPop} hasError={!!errors.base_year_start}
                    {...register('base_year_start', { validate: (v) => noPop || !!v || 'Required for a service' })} />
                </FormField>
                <FormField label="Base year end" htmlFor="base_year_end" required={!noPop} error={errors.base_year_end?.message}>
                  <Input id="base_year_end" type="date" disabled={noPop} hasError={!!errors.base_year_end}
                    {...register('base_year_end', { validate: (v) => noPop || !!v || 'Required for a service' })} />
                </FormField>
                <FormField label="Option years (0–4)" htmlFor="option_years">
                  <Input id="option_years" type="number" min={0} max={4} disabled={noPop}
                    {...register('option_years', { valueAsNumber: true, min: 0, max: 4 })} />
                </FormField>
              </div>
            </>
          )}
          <FormField
            label="Delivery date"
            htmlFor="delivery_schedule"
            required={!isService}
            error={errors.delivery_schedule?.message}
            helpText={isService ? undefined : 'Printed on FITARA as the estimated delivery date.'}
          >
            <Input id="delivery_schedule" type="date" hasError={!!errors.delivery_schedule}
              {...register('delivery_schedule', { validate: (v) => isService || !!v || 'Delivery date is required for a supply' })} />
          </FormField>
          <FormField label="Time constraint" htmlFor="time_constraint"><Input id="time_constraint" {...register('time_constraint')} /></FormField>
          <div>
            <span className="block text-sm font-medium text-gray-700 mb-1">NOAALink category (check all that apply)</span>
            <div className="flex flex-wrap gap-4">
              {NOAALINK_CATEGORIES.map(({ value, label }) => (
                <label key={value} htmlFor={`nl-${value}`} className="flex items-center gap-2 text-sm">
                  <input id={`nl-${value}`} type="checkbox" value={value} className="h-4 w-4 rounded border-gray-300"
                    {...register('noaalink_categories')} />
                  {label}
                </label>
              ))}
            </div>
          </div>
        </CardBody>
      </Card>

      <Card>
        <CardHeader><CardTitle>Narrative</CardTitle></CardHeader>
        <CardBody className="space-y-4">
          <FormField label="Purpose" htmlFor="purpose"><Textarea id="purpose" {...register('purpose')} /></FormField>
          <FormField label="Background" htmlFor="background"><Textarea id="background" {...register('background')} /></FormField>
        </CardBody>
      </Card>

      <WizardNav onNext={handleSubmit(submit)} isSubmitting={isSubmitting} />
    </form>
  );
}
