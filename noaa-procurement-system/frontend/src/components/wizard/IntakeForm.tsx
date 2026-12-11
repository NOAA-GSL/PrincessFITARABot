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
import { strictIsoDate } from '@/lib/dates';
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

/**
 * Which of the two fields the workflow app may also write were changed in this
 * form, against the values it was opened with. A value typed back as it was
 * counts as not changed.
 */
export interface IntakeFormEdited {
  procurement_name: boolean;
  purpose: boolean;
}

interface IntakeFormProps {
  onSubmit: (values: IntakeFormValues, edited: IntakeFormEdited) => void | Promise<void>;
  initial?: Partial<IntakeData>;
  isSubmitting?: boolean;
}

/** Help text for a stored value the date input cannot show (legacy free text). */
function previouslyEntered(stored: string | null | undefined): string | undefined {
  const text = stored?.trim();
  return text && !strictIsoDate(text) ? `Previously entered: ${text}` : undefined;
}

export function IntakeForm({ onSubmit, initial, isSubmitting }: IntakeFormProps) {
  // A stored kind is settled: no live re-suggestion for an existing intake.
  const isNew = !initial?.requirement_kind;
  const [userPicked, setUserPicked] = useState(false);

  const { register, handleSubmit, watch, setValue, trigger, formState: { errors, isSubmitted, dirtyFields } } = useForm<IntakeFormValues>({
    defaultValues: {
      requisition_number: initial?.requisition_number ?? '',
      procurement_name: initial?.procurement_name ?? '',
      contract_type: (initial?.contract_type as ContractType | undefined) ?? 'FFP',
      requirement_kind: initial?.requirement_kind ?? suggestRequirementKind(initial?.procurement_name ?? '').kind,
      contact_name: initial?.contact_name ?? '',
      contact_phone: initial?.contact_phone ?? '',
      contact_email: initial?.contact_email ?? '',
      office: initial?.office ?? '',
      field_delegate: initial?.field_delegate ?? '',
      base_year_start: strictIsoDate(initial?.base_year_start) ?? '',
      base_year_end: strictIsoDate(initial?.base_year_end) ?? '',
      no_period_of_performance: initial?.no_period_of_performance ?? false,
      noaalink_categories: initial?.noaalink_categories ?? [],
      option_years: initial?.option_years ?? 0,
      delivery_schedule: strictIsoDate(initial?.delivery_schedule) ?? '',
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

  // Which dates are required, and whether option years are checked, follows the
  // kind and the override; once a submit has shown their messages, keep them current.
  useEffect(() => {
    if (isSubmitted) void trigger(['base_year_start', 'base_year_end', 'option_years', 'delivery_schedule']);
  }, [kind, noPop, isSubmitted, trigger]);

  const suggestionReason = userPicked
    ? null
    : isNew ? liveSuggestion.reason : (initial?.requirement_kind_reason ?? null);
  // Nothing to explain on a new form until there is a title to judge.
  const shownReason = isNew && !title?.trim() ? null : suggestionReason;

  const deliveryHelp = [
    !isService && 'Printed on FITARA as the estimated delivery date.',
    previouslyEntered(initial?.delivery_schedule),
  ].filter(Boolean).join(' ');

  function submit(values: IntakeFormValues) {
    const service = values.requirement_kind === 'service';
    const noPeriod = service && !!values.no_period_of_performance;
    const { delivery_schedule, ...rest } = values;
    // Stored text the date input could not show stays as stored unless a date
    // replaces it: a blank is left out of the save rather than sent over it.
    const keepStoredDelivery = !delivery_schedule && !!previouslyEntered(initial?.delivery_schedule);
    // Read from the form's own record of what differs from the values it was
    // opened with: the intake as loaded may have changed since, the form has not.
    const edited = { procurement_name: !!dirtyFields.procurement_name, purpose: !!dirtyFields.purpose };
    return onSubmit({
      ...rest,
      ...(keepStoredDelivery ? {} : { delivery_schedule }),
      requirement_kind_reason: suggestionReason,
      // The override and option years belong to a service; a supply hides
      // their inputs and the override disables option years, so whatever was
      // left in them is not sent.
      no_period_of_performance: noPeriod,
      option_years: service && !noPeriod ? values.option_years : (initial?.option_years ?? 0),
    }, edited);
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
            <FormField label="Requirement kind" htmlFor="requirement_kind" required>
              <Select id="requirement_kind" aria-describedby="requirement_kind_reason"
                {...register('requirement_kind', { onChange: () => setUserPicked(true) })}>
                <option value="supply">Supply (goods delivered once)</option>
                <option value="service">Service (has a period of performance)</option>
              </Select>
              {/* Always rendered, so a change of the suggestion is announced. */}
              <p id="requirement_kind_reason" aria-live="polite" className="text-xs text-gray-500">{shownReason}</p>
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
                <FormField label="Base year start" htmlFor="base_year_start" required={!noPop}
                  error={errors.base_year_start?.message} helpText={previouslyEntered(initial?.base_year_start)}>
                  <Input id="base_year_start" type="date" disabled={noPop} hasError={!!errors.base_year_start}
                    {...register('base_year_start', {
                      validate: (v) => noPop || !!v || 'Required for a service',
                      deps: 'base_year_end',
                    })} />
                </FormField>
                <FormField label="Base year end" htmlFor="base_year_end" required={!noPop}
                  error={errors.base_year_end?.message} helpText={previouslyEntered(initial?.base_year_end)}>
                  <Input id="base_year_end" type="date" disabled={noPop} hasError={!!errors.base_year_end}
                    {...register('base_year_end', {
                      validate: (v, values) => {
                        if (noPop) return true;
                        if (!v) return 'Required for a service';
                        return !values.base_year_start || v >= values.base_year_start
                          || 'End date must be on or after the start date';
                      },
                    })} />
                </FormField>
                <FormField label="Option years (0–4)" htmlFor="option_years" error={errors.option_years?.message}>
                  <Input id="option_years" type="number" min={0} max={4} disabled={noPop} hasError={!!errors.option_years}
                    {...register('option_years', {
                      valueAsNumber: true,
                      min: noPop ? undefined : { value: 0, message: 'Enter 0 to 4' },
                      max: noPop ? undefined : { value: 4, message: 'Enter 0 to 4' },
                    })} />
                </FormField>
              </div>
            </>
          )}
          <FormField
            label="Delivery date"
            htmlFor="delivery_schedule"
            required={!isService}
            error={errors.delivery_schedule?.message}
            helpText={deliveryHelp}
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
