import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { Link } from 'react-router-dom';
import { Card, CardHeader, CardTitle, CardBody } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { FormField } from '@/components/ui/FormField';
import { Checkbox } from '@/components/ui/Checkbox';
import { QuoteEditForm } from '@/components/wizard/QuoteEditForm';
import type { IntakeData, ExtractedQuoteData } from '@/types';

export type ReviewGap = 'estimated_value' | 'base_year_start' | 'base_year_end' | 'vendor_name';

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

export function QuickStartReview({
  intakeId, quoteId: _quoteId, intake, quote, gaps, isGenerating, onGenerate,
}: QuickStartReviewProps) {
  const intakeForm = useForm<IntakeData>({ defaultValues: intake });
  const [quoteState, setQuoteState] = useState<ExtractedQuoteData>(quote);
  const [quoteDirty, setQuoteDirty] = useState(false);
  const [intakeDirtyFlag, setIntakeDirtyFlag] = useState(false);

  // Live values for the intake-side gap fields. Subscribing via watch() makes
  // the component re-render when the user fills a field, which re-evaluates
  // gapsRemaining and toggles the Generate button.
  const intakeGapsRemaining = gaps.some((g) =>
    g !== 'vendor_name'
      ? !intakeForm.watch(g as keyof IntakeData)
      : false,
  );
  const quoteGapsRemaining = gaps.includes('vendor_name') ? !quoteState.vendor_name : false;
  const gapsRemaining = intakeGapsRemaining || quoteGapsRemaining;

  function flagged(field: ReviewGap) {
    return gaps.includes(field) ? GAP_HELPER : undefined;
  }

  function submit() {
    intakeForm.handleSubmit((values) => {
      onGenerate({
        intake: values,
        intakeDirty: intakeDirtyFlag,
        quote: quoteState,
        quoteDirty,
      });
    })();
  }

  return (
    <div className="space-y-6 pb-32">
      <h1 className="text-2xl font-bold text-gray-900">Review and generate</h1>
      <p className="text-sm text-gray-600">
        We pre-filled this from your quote and team defaults. Edit anything that's wrong, then Generate.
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
            <FormField label="Requirement type" htmlFor="rev-rtype">
              <Select id="rev-rtype" {...intakeForm.register('requirement_type')}>
                <option value="IT">IT</option>
                <option value="Services">Services</option>
                <option value="Supplies">Supplies</option>
              </Select>
            </FormField>
          </Section>

          <Section title="Cost & schedule">
            <FormField label="Estimated value" htmlFor="rev-est" error={flagged('estimated_value')}>
              <Input id="rev-est" {...intakeForm.register('estimated_value')} />
            </FormField>
            <FormField label="Base year start" htmlFor="rev-bys" error={flagged('base_year_start')}>
              <Input id="rev-bys" type="date" {...intakeForm.register('base_year_start')} />
            </FormField>
            <FormField label="Base year end" htmlFor="rev-bye" error={flagged('base_year_end')}>
              <Input id="rev-bye" type="date" {...intakeForm.register('base_year_end')} />
            </FormField>
            <FormField label="Delivery schedule" htmlFor="rev-del">
              <Input id="rev-del" type="date" {...intakeForm.register('delivery_schedule')} />
            </FormField>
            <FormField label="Option years" htmlFor="rev-opt">
              <Input id="rev-opt" type="number" min="0" max="4" {...intakeForm.register('option_years', { valueAsNumber: true })} />
            </FormField>
          </Section>

          <Section title="Compliance">
            <FormField label="Section 508 applicable" htmlFor="rev-508">
              <Checkbox id="rev-508" {...intakeForm.register('section_508_applicable')} />
            </FormField>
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
              <Input id="rev-itia" {...intakeForm.register('itia_number')} />
            </FormField>
            <FormField label="FAAPS number" htmlFor="rev-faaps">
              <Input id="rev-faaps" {...intakeForm.register('faaps_number')} />
            </FormField>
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

      {/* Card 2 — Extracted quote */}
      <Card>
        <CardHeader><CardTitle>Extracted quote</CardTitle></CardHeader>
        <CardBody>
          {gaps.includes('vendor_name') && (
            <p className="mb-3 text-xs text-red-600">{GAP_HELPER}</p>
          )}
          <QuoteEditForm
            initial={quote}
            onSave={(data) => { setQuoteState(data); setQuoteDirty(true); }}
            onCancel={() => { /* keep latest committed state */ }}
          />
        </CardBody>
      </Card>

      {/* Sticky footer */}
      <div className="fixed bottom-0 inset-x-0 bg-white border-t border-gray-200 px-6 py-3 flex items-center justify-end gap-3 z-10">
        <Link to={`/new/${intakeId}`} className="text-sm text-noaa-blue underline">
          Edit in full wizard
        </Link>
        <div className="flex flex-col items-end gap-1">
          <span className="text-xs text-gray-500">If you edited the quote, click "Save" in the quote card first.</span>
          <Button onClick={submit} disabled={isGenerating || gapsRemaining}>
            {isGenerating ? 'Generating…' : 'Generate package'}
          </Button>
        </div>
      </div>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <h3 className="text-sm font-semibold text-gray-700 mb-2">{title}</h3>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">{children}</div>
    </div>
  );
}
