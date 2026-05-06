import { useForm } from 'react-hook-form';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { Textarea } from '@/components/ui/Textarea';
import { Checkbox } from '@/components/ui/Checkbox';
import { FormField } from '@/components/ui/FormField';
import { Card, CardBody, CardHeader, CardTitle } from '@/components/ui/Card';
import { WizardNav } from './WizardNav';
import { useDefaults } from '@/hooks/useDefaults';
import type { IntakeData } from '@/types';

export interface ComplianceFormValues {
  is_it_purchase: boolean;
  section_508_applicable: boolean;
  ict_item_name?: string;
  system_name?: string;
  faaps_number?: string;
  itia_number?: string;
  fisma_id?: string;
  is_renewal: boolean;
  is_sole_source: boolean;
  sole_source_rationale_type?: string;
  sole_source_rationale?: string;
}

interface ComplianceFormProps {
  onSubmit: (values: ComplianceFormValues) => void | Promise<void>;
  onBack: () => void;
  initial?: Partial<IntakeData>;
  isSubmitting?: boolean;
}

export function ComplianceForm({ onSubmit, onBack, initial, isSubmitting }: ComplianceFormProps) {
  const { register, watch, handleSubmit, formState } = useForm<ComplianceFormValues>({
    mode: 'onTouched',
    defaultValues: {
      is_it_purchase: initial?.is_it_purchase ?? false,
      section_508_applicable: initial?.section_508_applicable ?? false,
      ict_item_name: initial?.ict_item_name ?? '',
      system_name: initial?.system_name ?? '',
      faaps_number: initial?.faaps_number ?? '',
      itia_number: initial?.itia_number ?? '',
      fisma_id: initial?.fisma_id ?? '',
      is_renewal: initial?.is_renewal ?? false,
      is_sole_source: initial?.is_sole_source ?? false,
      sole_source_rationale_type: initial?.sole_source_rationale_type ?? '',
      sole_source_rationale: initial?.sole_source_rationale ?? '',
    },
  });

  const defaultsQuery = useDefaults();
  const itiaThreshold = defaultsQuery.data?.itia?.threshold_usd ?? 150_000;

  const showIctItem = watch('section_508_applicable');
  const showSoleSource = watch('is_sole_source');
  const isItPurchase = watch('is_it_purchase');

  // Estimated value lives on a different wizard step — read it from the parent's
  // snapshot. If the user changed it after entering this step they need to navigate
  // back, which causes `initial` to refresh.
  const estimatedValueNum = parseEstimatedValue(initial?.estimated_value);
  const itiaRequired = isItPurchase && estimatedValueNum != null && estimatedValueNum > itiaThreshold;
  const itiaError = formState.errors.itia_number?.message;

  return (
    <form onSubmit={handleSubmit(onSubmit)} className="space-y-6">
      <Card>
        <CardHeader><CardTitle>Compliance flags</CardTitle></CardHeader>
        <CardBody className="space-y-4">
          <label htmlFor="is_it_purchase" className="flex items-center gap-2">
            <Checkbox id="is_it_purchase" {...register('is_it_purchase')} />
            <span className="text-sm text-gray-700">IT purchase</span>
          </label>
          <label htmlFor="section_508_applicable" className="flex items-center gap-2">
            <Checkbox id="section_508_applicable" {...register('section_508_applicable')} />
            <span className="text-sm text-gray-700">Section 508 applicable</span>
          </label>
          {showIctItem && (
            <FormField label="ICT item name" htmlFor="ict_item_name">
              <Input id="ict_item_name" {...register('ict_item_name')} />
            </FormField>
          )}
          <div className="grid grid-cols-2 gap-4">
            <FormField label="System name" htmlFor="system_name"><Input id="system_name" {...register('system_name')} /></FormField>
            <FormField label="FAAPS number" htmlFor="faaps_number"><Input id="faaps_number" {...register('faaps_number')} /></FormField>
            <FormField
              label="ITIA number"
              htmlFor="itia_number"
              required={itiaRequired}
              error={itiaError}
              helpText={
                itiaRequired
                  ? `Required: IT procurement above $${itiaThreshold.toLocaleString()} needs a unique ITIA number.`
                  : undefined
              }
            >
              <Input
                id="itia_number"
                hasError={!!itiaError}
                {...register('itia_number', {
                  validate: (v) => {
                    if (itiaRequired && !v?.trim()) {
                      return `IT procurement above $${itiaThreshold.toLocaleString()} requires a unique ITIA number.`;
                    }
                    return true;
                  },
                })}
              />
            </FormField>
            <FormField label="FISMA ID" htmlFor="fisma_id"><Input id="fisma_id" {...register('fisma_id')} /></FormField>
          </div>
          <label htmlFor="is_renewal" className="flex items-center gap-2">
            <Checkbox id="is_renewal" {...register('is_renewal')} />
            <span className="text-sm text-gray-700">Renewal</span>
          </label>
          <label htmlFor="is_sole_source" className="flex items-center gap-2">
            <Checkbox id="is_sole_source" {...register('is_sole_source')} />
            <span className="text-sm text-gray-700">Sole source</span>
          </label>
          {showSoleSource && (
            <>
              <FormField label="Sole source rationale type" htmlFor="sole_source_rationale_type">
                <Select id="sole_source_rationale_type" {...register('sole_source_rationale_type')}>
                  <option value="">— Select —</option>
                  <option value="brand_name_or_equal">Brand name or equal</option>
                  <option value="brand_name_only">Brand name only</option>
                  <option value="sole_source">Sole source</option>
                  <option value="urgency">Urgency</option>
                </Select>
              </FormField>
              <FormField label="Sole source rationale" htmlFor="sole_source_rationale">
                <Textarea id="sole_source_rationale" rows={4} {...register('sole_source_rationale')} />
              </FormField>
            </>
          )}
        </CardBody>
      </Card>

      <WizardNav onBack={onBack} onNext={handleSubmit(onSubmit)} isSubmitting={isSubmitting} />
    </form>
  );
}

function parseEstimatedValue(raw: unknown): number | null {
  if (raw == null || raw === '') return null;
  const cleaned = String(raw).replace(/,/g, '').trim();
  if (!cleaned) return null;
  const n = parseFloat(cleaned);
  return Number.isFinite(n) ? n : null;
}
