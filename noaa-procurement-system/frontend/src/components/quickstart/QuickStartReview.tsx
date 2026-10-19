import { useEffect, useState } from 'react';
import { useForm } from 'react-hook-form';
import { Link } from 'react-router';
import { useIsMutating } from '@tanstack/react-query';
import { ArrowLeft } from 'lucide-react';
import { Card, CardHeader, CardTitle, CardBody } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { FormField } from '@/components/ui/FormField';
import { QuoteEditForm } from '@/components/wizard/QuoteEditForm';
import { EstimateSection } from '@/components/estimate/EstimateSection';
import { ChecklistPreview } from '@/components/packages/ChecklistPreview';
import { SourcingSection } from '@/components/sourcing/SourcingSection';
import { useEstimate, useEstimateIsSaving } from '@/hooks/useEstimate';
import { useDefaults } from '@/hooks/useDefaults';
import { intakeUpdateKey, useChecklistPreview, useIntake, useUpdateIntake } from '@/hooks/useIntake';
import { useEffectivePriceBasis } from '@/hooks/usePriceBasis';
import { strictIsoDate, toIsoDate } from '@/lib/dates';
import { isResearching } from '@/lib/estimate';
import { formatCurrency } from '@/lib/format';
import { NO_QUOTE_PRICES_MESSAGE, quoteTotal } from '@/lib/priceBasis';
import { NOAALINK_CATEGORIES, deriveItiaNumber } from '@/lib/deriveIntake';
import type { UpdateIntakeRequest } from '@/api/intake';
import type { IntakeData, ExtractedQuoteData } from '@/types';

export type ReviewGap = 'vendor_name' | 'section_508_applicable';

export interface ReviewGenerateArgs {
  intake: IntakeData;
  intakeDirty: boolean;
  quote: ExtractedQuoteData;
  quoteDirty: boolean;
}

export interface QuickStartReviewProps {
  intakeId: string;
  quoteId: string;
  intake: IntakeData;
  quote: ExtractedQuoteData;
  gaps: ReviewGap[];
  isGenerating: boolean;
  onGenerate: (args: ReviewGenerateArgs) => void;
}

const GAP_HELPER = "Required — extraction didn't find this";
const COMPLIANCE_HELPER = 'Required — please confirm whether Section 508 applies to this procurement';

export function QuickStartReview({
  intakeId, quoteId, intake, quote, gaps, isGenerating, onGenerate,
}: QuickStartReviewProps) {
  const intakeForm = useForm<IntakeData>({
    defaultValues: {
      ...intake,
      // A date input shows anything but a date as blank, so a stored value it
      // cannot show (legacy free text) starts empty and is asked for again.
      base_year_start: strictIsoDate(intake.base_year_start) ?? '',
      base_year_end: strictIsoDate(intake.base_year_end) ?? '',
      delivery_schedule: strictIsoDate(intake.delivery_schedule) ?? '',
    },
  });
  const { setValue } = intakeForm;

  const [quoteState, setQuoteState] = useState<ExtractedQuoteData>(quote);

  // The estimated value is the estimate's total, or the quote's while the
  // intake is opted out of the independent estimate; Generate waits for one.
  const estimateQuery = useEstimate(intakeId);
  const preview = useChecklistPreview(intakeId);
  // Codes suggested in the background arrive after the review mounts, so Sourcing reads the cached intake.
  const live = useIntake(intakeId).data?.data ?? intake;
  const optedOut = useEffectivePriceBasis(intake) === 'vendor_quote';
  const estimateTotal = optedOut
    ? quoteTotal(quoteState)
    : estimateQuery.data?.ready ? estimateQuery.data.base_year_total : null;
  const estimateReady = estimateTotal !== null;
  const researching = !optedOut && isResearching(estimateQuery.data);
  // The kind, the IT question and the sole-source question decide the checklist
  // preview, which follows the saved intake, so each is saved as it changes.
  // Not while generating: the package would not reflect an answer saved then,
  // so the three controls are disabled and their handlers do nothing.
  const updateIntake = useUpdateIntake(intakeId);
  async function saveAnswer(answer: Pick<UpdateIntakeRequest,
    'is_it_purchase' | 'is_sole_source' | 'requirement_kind' | 'requirement_kind_reason'>) {
    try {
      await updateIntake.mutateAsync(answer);
    } catch {
      /* toast handled globally; Generate saves the whole form again */
    }
  }
  // A switch of price basis or an answer still being saved is not final.
  const isSavingIntake = useIsMutating({ mutationKey: intakeUpdateKey(intakeId) }) > 0;
  // The total describes the last saved state; wait for edits in flight to land.
  const estimateSaving = useEstimateIsSaving(intakeId);

  // ITIA auto-fill follows the estimate total until the user types their own.
  const itiaDefaults = useDefaults().data?.itia;
  const defaultItiaNumber = itiaDefaults?.default_number ?? 'ITIA-0-26-0001';
  const itiaThresholdUsd = itiaDefaults?.threshold_usd ?? 150_000;
  const [itiaTouched, setItiaTouched] = useState(!!intake.itia_number);
  useEffect(() => {
    if (itiaTouched) return;
    setValue('itia_number', deriveItiaNumber(estimateTotal, defaultItiaNumber, itiaThresholdUsd));
  }, [itiaTouched, estimateTotal, defaultItiaNumber, itiaThresholdUsd, setValue]);
  const [quoteDirty, setQuoteDirty] = useState(false);
  const [intakeDirtyFlag, setIntakeDirtyFlag] = useState(false);

  // Live values for the intake-side gap fields. Subscribing via watch() makes
  // the component re-render when the user fills a field, which re-evaluates
  // gapsRemaining and toggles the Generate button.
  const live508 = intakeForm.watch('section_508_applicable');
  const live508Reason = intakeForm.watch('section_508_not_applicable_reason');
  // Dates follow the kind: a supply needs a delivery date; a service needs its
  // base-year dates unless the person says it has no period of performance.
  const liveKind = intakeForm.watch('requirement_kind');
  const liveNoPop = intakeForm.watch('no_period_of_performance');
  const liveDelivery = intakeForm.watch('delivery_schedule');
  const liveStart = intakeForm.watch('base_year_start');
  const liveEnd = intakeForm.watch('base_year_end');
  const isService = liveKind === 'service';
  const deliveryMissing = !isService && !liveDelivery;
  const periodMissing = isService && !liveNoPop && (!liveStart || !liveEnd);
  const liveReason = intakeForm.watch('requirement_kind_reason');

  // IT-or-not drives Section 508 and FITARA; quick-start has no other place to ask.
  const liveIt = intakeForm.watch('is_it_purchase');
  const itRequired = liveIt === null || liveIt === undefined;
  // When the user picks "No", they must also pick a reason — same blocking
  // pattern as the primary 508 question.
  const reasonRequired = live508 === false && !live508Reason;

  const liveSoleSource = intakeForm.watch('is_sole_source');
  const liveSoleRationaleType = intakeForm.watch('sole_source_rationale_type');
  // Sole-source is a required user choice (like 508). Block Generate until
  // they pick Yes or No, and if Yes, also pick a rationale type.
  const soleSourceRequired = liveSoleSource === null || liveSoleSource === undefined;
  const soleRationaleRequired = liveSoleSource === true && !liveSoleRationaleType;
  // The 508 answer is the only gap on the intake side. false is a valid
  // choice; only null/undefined counts as unfilled.
  const intakeGapsRemaining = gaps.includes('section_508_applicable')
    && (live508 === null || live508 === undefined);
  const quoteGapsRemaining = gaps.includes('vendor_name') ? !quoteState.vendor_name : false;
  const gapsRemaining = intakeGapsRemaining || quoteGapsRemaining || reasonRequired || soleSourceRequired
    || soleRationaleRequired || itRequired || deliveryMissing || periodMissing
    || !estimateReady || estimateSaving || isSavingIntake;

  function flagged(field: ReviewGap) {
    if (!gaps.includes(field)) return undefined;
    return field === 'section_508_applicable' ? COMPLIANCE_HELPER : GAP_HELPER;
  }

  function submit() {
    intakeForm.handleSubmit((values) => {
      // estimated_value is derived by the backend and price_basis has its own
      // control; never send either from this form.
      const { estimated_value: _derived, price_basis: _basis, ...rest } = values;
      onGenerate({
        // The override belongs to a service; a supply hides its checkbox, so a
        // tick left from before the switch is not sent.
        intake: rest.requirement_kind === 'service' ? rest : { ...rest, no_period_of_performance: false },
        intakeDirty: intakeDirtyFlag,
        quote: quoteState,
        quoteDirty,
      });
    })();
  }

  return (
    <div className="space-y-6 pb-32">
      <Link to="/" className="inline-flex items-center text-sm text-noaa-blue hover:underline">
        <ArrowLeft className="h-4 w-4 mr-1" /> Back to dashboard
      </Link>
      <h1 className="text-2xl font-bold text-gray-900">Review and generate</h1>
      <p className="text-sm text-gray-600">
        {researching
          ? "We pre-filled this from your quote and team defaults. Prices are being researched now and fill in below as they arrive. Edit anything that's wrong in the meantime."
          : "We pre-filled this from your quote and team defaults. Edit anything that's wrong, price the estimate from independent sources, then Generate."}
      </p>

      {/* Card 1 — Derived intake */}
      <Card>
        <CardHeader><CardTitle>Derived intake</CardTitle></CardHeader>
        <CardBody className="space-y-6" onChange={() => setIntakeDirtyFlag(true)}>
          <Section title="Basics">
            <FormField label="Requisition #" htmlFor="rev-pr">
              <Input id="rev-pr" value={intake.requisition_number} readOnly disabled />
            </FormField>
            <FormField label="Procurement title" htmlFor="rev-title">
              <Input id="rev-title" {...intakeForm.register('procurement_name')} />
            </FormField>
            <FormField label="IRD number" htmlFor="rev-ird">
              <Input id="rev-ird" {...intakeForm.register('ird_number')} />
            </FormField>
            <FormField label="Contract type" htmlFor="rev-ctype">
              <Select id="rev-ctype" {...intakeForm.register('contract_type')}>
                <option value="FFP">FFP</option>
                <option value="CPFF">CPFF</option>
                <option value="TM">TM</option>
              </Select>
            </FormField>
            <FormField label="Requirement kind" htmlFor="rev-kind" helpText={liveReason ?? undefined}>
              <Select id="rev-kind" disabled={isGenerating} {...intakeForm.register('requirement_kind', {
                onChange: (e) => {
                  if (isGenerating) return;
                  intakeForm.setValue('requirement_kind_reason', null, { shouldDirty: true });
                  void saveAnswer({ requirement_kind: e.target.value, requirement_kind_reason: null });
                },
              })}>
                <option value="supply">Supply (goods delivered once)</option>
                <option value="service">Service (has a period of performance)</option>
              </Select>
            </FormField>
          </Section>

          <Section title="Cost & schedule">
            <FormField label="Estimated value" htmlFor="rev-est" helpText="Set by the independent cost estimate below.">
              <Input id="rev-est" readOnly disabled placeholder="Estimate not ready"
                value={estimateReady ? formatCurrency(estimateTotal) : ''} />
            </FormField>
            {isService && (
              <label htmlFor="rev-no-pop" className="flex items-center gap-2 text-sm font-medium text-gray-700 md:col-span-2">
                <input id="rev-no-pop" type="checkbox" className="h-4 w-4 rounded border-gray-300"
                  {...intakeForm.register('no_period_of_performance')} />
                No Period of Performance (this service has none)
              </label>
            )}
            {isService && (
              <>
                <FormField label="Base year start" htmlFor="rev-bys" required={!liveNoPop}
                  error={periodMissing && !liveStart ? 'Required for a service' : undefined}>
                  <Input id="rev-bys" type="date" disabled={liveNoPop ?? false} {...intakeForm.register('base_year_start')} />
                  <PreviouslyEntered stored={intake.base_year_start} />
                </FormField>
                <FormField label="Base year end" htmlFor="rev-bye" required={!liveNoPop}
                  error={periodMissing && !liveEnd ? 'Required for a service' : undefined}>
                  <Input id="rev-bye" type="date" disabled={liveNoPop ?? false} {...intakeForm.register('base_year_end')} />
                  <PreviouslyEntered stored={intake.base_year_end} />
                </FormField>
                <FormField label="Option years" htmlFor="rev-opt">
                  <Input id="rev-opt" type="number" min="0" max="4" disabled={liveNoPop ?? false} {...intakeForm.register('option_years', { valueAsNumber: true })} />
                </FormField>
              </>
            )}
            <FormField label="Delivery date" htmlFor="rev-del" required={!isService}
              error={deliveryMissing ? 'Required for a supply' : undefined}
              helpText={isService ? undefined : 'Printed on FITARA as the estimated delivery date.'}>
              <Input id="rev-del" type="date" {...intakeForm.register('delivery_schedule')} />
              <PreviouslyEntered stored={intake.delivery_schedule} />
            </FormField>
          </Section>

          <Section title="NOAALink category">
            <div className="md:col-span-2">
              <p className="text-sm text-gray-600 mb-2">Type of requirement (check all that apply)</p>
              <div className="flex flex-wrap gap-4">
                {NOAALINK_CATEGORIES.map(({ value, label }) => (
                  <label key={value} htmlFor={`rev-nl-${value}`} className="flex items-center gap-2 text-sm">
                    <input
                      id={`rev-nl-${value}`}
                      type="checkbox"
                      value={value}
                      className="h-4 w-4 rounded border-gray-300"
                      {...intakeForm.register('noaalink_categories')}
                    />
                    {label}
                  </label>
                ))}
              </div>
            </div>
          </Section>

          <Section title="Compliance">
            {/* A group of radios, not a FormField: the question labels the group, not one answer. */}
            <div
              role="radiogroup"
              aria-labelledby="rev-it-label"
              aria-required="true"
              aria-describedby={itRequired ? 'rev-it-error' : undefined}
              className="space-y-1"
            >
              <span id="rev-it-label" className="block text-sm font-medium text-gray-700">IT purchase?</span>
              <div className="flex gap-4 items-center pt-1">
                <label className="flex items-center gap-1 text-sm">
                  <input id="rev-it-yes" type="radio" name="rev-it" disabled={isGenerating} checked={liveIt === true}
                    onChange={() => {
                      if (isGenerating) return;
                      intakeForm.setValue('is_it_purchase', true, { shouldDirty: true });
                      void saveAnswer({ is_it_purchase: true });
                    }} />
                  <span>Yes</span>
                </label>
                <label className="flex items-center gap-1 text-sm">
                  <input id="rev-it-no" type="radio" name="rev-it" disabled={isGenerating} checked={liveIt === false}
                    onChange={() => {
                      if (isGenerating) return;
                      intakeForm.setValue('is_it_purchase', false, { shouldDirty: true });
                      void saveAnswer({ is_it_purchase: false });
                    }} />
                  <span>No</span>
                </label>
              </div>
              {itRequired && (
                <p id="rev-it-error" className="text-xs text-red-600" role="alert">
                  Required — please confirm whether this is an IT purchase
                </p>
              )}
            </div>
            <FormField label="Section 508 applicable" htmlFor="rev-508-yes" error={flagged('section_508_applicable')}>
              <div className="flex gap-4 items-center pt-1">
                <label className="flex items-center gap-1 text-sm">
                  <input
                    id="rev-508-yes"
                    type="radio"
                    name="rev-508"
                    checked={live508 === true}
                    onChange={() => {
                      intakeForm.setValue('section_508_applicable', true, { shouldDirty: true });
                      // Clear any previously-set reason so it doesn't get
                      // PUT alongside section_508_applicable=true.
                      intakeForm.setValue('section_508_not_applicable_reason', null, { shouldDirty: true });
                    }}
                  />
                  <span>Yes</span>
                </label>
                <label className="flex items-center gap-1 text-sm">
                  <input
                    id="rev-508-no"
                    type="radio"
                    name="rev-508"
                    checked={live508 === false}
                    onChange={() => intakeForm.setValue('section_508_applicable', false, { shouldDirty: true })}
                  />
                  <span>No</span>
                </label>
              </div>
            </FormField>
            {live508 === false && (
              <FormField
                label="Why doesn't Section 508 apply?"
                htmlFor="rev-508-reason-1"
                error={reasonRequired ? 'Required — please pick a reason' : undefined}
              >
                <div className="flex flex-col gap-1 pt-1">
                  <label className="flex items-start gap-2 text-sm">
                    <input
                      id="rev-508-reason-1"
                      type="radio"
                      name="rev-508-reason"
                      className="mt-0.5"
                      checked={live508Reason === '1'}
                      onChange={() => intakeForm.setValue('section_508_not_applicable_reason', '1', { shouldDirty: true })}
                    />
                    <span>Component / internal replacement part with no user controls</span>
                  </label>
                  <label className="flex items-start gap-2 text-sm">
                    <input
                      id="rev-508-reason-2"
                      type="radio"
                      name="rev-508-reason"
                      className="mt-0.5"
                      checked={live508Reason === '2'}
                      onChange={() => intakeForm.setValue('section_508_not_applicable_reason', '2', { shouldDirty: true })}
                    />
                    <span>No controls that fall under Section 508 technical standards (e.g. USB-only)</span>
                  </label>
                </div>
              </FormField>
            )}
            <FormField label="ICT item name" htmlFor="rev-ict">
              <Input id="rev-ict" {...intakeForm.register('ict_item_name')} />
            </FormField>
            <FormField label="System name" htmlFor="rev-sys">
              <Input id="rev-sys" {...intakeForm.register('system_name')} />
            </FormField>
            <FormField label="FISMA ID" htmlFor="rev-fisma">
              <Input id="rev-fisma" {...intakeForm.register('fisma_id')} />
            </FormField>
            <FormField label="ITIA number" htmlFor="rev-itia">
              <Input id="rev-itia" {...intakeForm.register('itia_number', { onChange: () => setItiaTouched(true) })} />
            </FormField>
            <FormField label="FAAPS number" htmlFor="rev-faaps">
              <Input id="rev-faaps" {...intakeForm.register('faaps_number')} />
            </FormField>
          </Section>

          <Section title="Sole-source / brand-name">
            <FormField
              label="Sole-source or brand-name procurement?"
              htmlFor="rev-ss-no"
              error={soleSourceRequired ? 'Required — please confirm whether this is a sole-source procurement' : undefined}
            >
              <div className="flex gap-4 items-center pt-1">
                <label className="flex items-center gap-1 text-sm">
                  <input
                    id="rev-ss-no"
                    type="radio"
                    name="rev-ss"
                    disabled={isGenerating}
                    checked={liveSoleSource === false}
                    onChange={() => {
                      if (isGenerating) return;
                      intakeForm.setValue('is_sole_source', false, { shouldDirty: true });
                      intakeForm.setValue('sole_source_rationale_type', null, { shouldDirty: true });
                      intakeForm.setValue('sole_source_rationale', null, { shouldDirty: true });
                      void saveAnswer({ is_sole_source: false });
                    }}
                  />
                  <span>No</span>
                </label>
                <label className="flex items-center gap-1 text-sm">
                  <input
                    id="rev-ss-yes"
                    type="radio"
                    name="rev-ss"
                    disabled={isGenerating}
                    checked={liveSoleSource === true}
                    onChange={() => {
                      if (isGenerating) return;
                      intakeForm.setValue('is_sole_source', true, { shouldDirty: true });
                      void saveAnswer({ is_sole_source: true });
                    }}
                  />
                  <span>Yes</span>
                </label>
              </div>
            </FormField>
            {liveSoleSource === true && (
              <>
                <FormField
                  label="Rationale"
                  htmlFor="rev-ss-rt-1"
                  error={soleRationaleRequired ? 'Required — please pick a rationale' : undefined}
                >
                  <div className="flex flex-col gap-1 pt-1">
                    <label className="flex items-start gap-2 text-sm">
                      <input
                        id="rev-ss-rt-1"
                        type="radio"
                        name="rev-ss-rt"
                        className="mt-0.5"
                        checked={liveSoleRationaleType === '1'}
                        onChange={() => intakeForm.setValue('sole_source_rationale_type', '1', { shouldDirty: true })}
                      />
                      <span>Brand Name — essential to requirement; similar products do not meet needs</span>
                    </label>
                    <label className="flex items-start gap-2 text-sm">
                      <input
                        id="rev-ss-rt-2"
                        type="radio"
                        name="rev-ss-rt"
                        className="mt-0.5"
                        checked={liveSoleRationaleType === '2'}
                        onChange={() => intakeForm.setValue('sole_source_rationale_type', '2', { shouldDirty: true })}
                      />
                      <span>Compatibility with existing systems or equipment</span>
                    </label>
                    <label className="flex items-start gap-2 text-sm">
                      <input
                        id="rev-ss-rt-3"
                        type="radio"
                        name="rev-ss-rt"
                        className="mt-0.5"
                        checked={liveSoleRationaleType === '3'}
                        onChange={() => intakeForm.setValue('sole_source_rationale_type', '3', { shouldDirty: true })}
                      />
                      <span>Exclusive Licensing Agreement / Restrictive Rights / Authorized Reseller</span>
                    </label>
                  </div>
                </FormField>
                <FormField label="Justification (optional — auto-generated if blank)" htmlFor="rev-ss-rationale">
                  <Input id="rev-ss-rationale" {...intakeForm.register('sole_source_rationale')} />
                </FormField>
              </>
            )}
          </Section>

          <Section title="Contacts">
            <FormField label="Contact name" htmlFor="rev-cname">
              <Input id="rev-cname" {...intakeForm.register('contact_name')} />
            </FormField>
            <FormField label="Contact phone" htmlFor="rev-cphone">
              <Input id="rev-cphone" {...intakeForm.register('contact_phone')} />
            </FormField>
            <FormField label="Contact email" htmlFor="rev-cemail">
              <Input id="rev-cemail" type="email" {...intakeForm.register('contact_email')} />
            </FormField>
            <FormField label="Office" htmlFor="rev-office">
              <Input id="rev-office" {...intakeForm.register('office')} />
            </FormField>
            <FormField label="Field delegate" htmlFor="rev-fd">
              <Input id="rev-fd" {...intakeForm.register('field_delegate')} />
            </FormField>
          </Section>
        </CardBody>
      </Card>

      {/* Card 2 — Independent estimate */}
      <Card>
        <CardHeader><CardTitle>Independent cost estimate</CardTitle></CardHeader>
        <CardBody>
          <EstimateSection intakeId={intakeId} quoteId={quoteId} intake={intake} quote={quoteState} />
        </CardBody>
      </Card>

      {/* Card 3 — Extracted quote */}
      <Card>
        <CardHeader><CardTitle>Extracted quote</CardTitle></CardHeader>
        <CardBody>
          {gaps.includes('vendor_name') && (
            <p className="mb-3 text-xs text-red-600">{GAP_HELPER}</p>
          )}
          <QuoteEditForm
            initial={normalizeQuoteDates(quote)}
            onSave={(data) => { setQuoteState(data); setQuoteDirty(true); }}
            onCancel={() => { /* keep latest committed state */ }}
          />
        </CardBody>
      </Card>

      {/* Card 4 — What generation will produce */}
      <Card>
        <CardHeader><CardTitle>This package will include</CardTitle></CardHeader>
        <CardBody>
          <ChecklistPreview entries={preview.data?.entries} isLoading={preview.isLoading} />
          <p className="mt-3 text-xs text-gray-500">
            Based on the saved intake. The requirement kind, IT purchase and sole-source answers are saved as you
            change them; everything else above is saved when you generate.
          </p>
        </CardBody>
      </Card>

      <SourcingSection intakeId={intakeId} intake={live} compact disabled={isGenerating} />

      {/* Sticky footer */}
      <div className="fixed bottom-0 inset-x-0 bg-white border-t border-gray-200 px-6 py-3 flex items-center justify-end gap-3 z-10">
        <Link to={`/new/${intakeId}`} className="text-sm text-noaa-blue underline">
          Edit in full wizard
        </Link>
        <div className="flex flex-col items-end gap-1">
          <span className="text-xs text-gray-500">
            {generateStatus({ optedOut, estimateReady, researching })}
          </span>
          <Button onClick={submit} disabled={isGenerating || gapsRemaining}>
            {isGenerating ? 'Generating…' : 'Generate package'}
          </Button>
        </div>
      </div>
    </div>
  );
}

function generateStatus(
  { optedOut, estimateReady, researching }: { optedOut: boolean; estimateReady: boolean; researching: boolean },
): string {
  const saveReminder = 'If you edited the quote, click "Save" in the quote card first.';
  if (optedOut) {
    return estimateReady
      ? `Priced from the vendor quote. ${saveReminder}`
      : NO_QUOTE_PRICES_MESSAGE;
  }
  if (estimateReady) return saveReminder;
  return researching ? 'Prices are still being researched.' : 'Finish the cost estimate to enable Generate.';
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <h3 className="text-sm font-semibold text-gray-700 mb-2">{title}</h3>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">{children}</div>
    </div>
  );
}

// A stored value the date input cannot show (legacy free text). Same wording
// as the Intake form's help text, but its own line under the input: FormField
// hides help text while an error shows, and here "Required" shows at once.
function PreviouslyEntered({ stored }: { stored: string | null | undefined }) {
  const text = stored?.trim();
  if (!text || strictIsoDate(text)) return null;
  return <p className="text-xs text-gray-500">{`Previously entered: ${text}`}</p>;
}

// LLMs return MM/DD/YYYY but <input type="date"> needs YYYY-MM-DD. Convert
// before handing to QuoteEditForm so the user actually sees the dates.
function normalizeQuoteDates(q: ExtractedQuoteData): ExtractedQuoteData {
  return {
    ...q,
    quote_date: toIsoDate(q.quote_date) ?? q.quote_date,
    valid_until: toIsoDate(q.valid_until) ?? q.valid_until,
    period_start: toIsoDate(q.period_start) ?? q.period_start,
    period_end: toIsoDate(q.period_end) ?? q.period_end,
  };
}
