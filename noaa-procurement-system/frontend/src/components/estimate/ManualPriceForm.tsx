import { useForm } from 'react-hook-form';
import { Input } from '@/components/ui/Input';
import { FormField } from '@/components/ui/FormField';
import { Button } from '@/components/ui/Button';
import type { EstimateLine } from '@/types';

interface ManualPriceValues {
  manual_unit_price: number;
  manual_note: string;
}

interface ManualPriceFormProps {
  line: EstimateLine;
  onSave: (values: ManualPriceValues) => void | Promise<void>;
  onClear: () => void | Promise<void>;
  isSubmitting?: boolean;
}

/**
 * One form, two meanings. With sources on the line it overrides the suggested
 * median; with none it records a price for a line where no independent pricing
 * could be found. Both need a written explanation.
 */
export function ManualPriceForm({ line, onSave, onClear, isSubmitting }: ManualPriceFormProps) {
  const hasSources = line.sources.length > 0;
  const hasManual = line.manual_unit_price != null;
  const { register, handleSubmit, formState: { errors } } = useForm<ManualPriceValues>({
    defaultValues: {
      manual_unit_price: line.manual_unit_price ?? undefined,
      manual_note: line.manual_note ?? '',
    },
  });

  const priceLabel = hasSources ? 'Override unit price' : 'Unit price';
  const noteLabel = hasSources ? 'Override note' : 'Reason no independent pricing was found';
  const noteError = hasSources ? 'An override needs a note' : 'A reason is required';

  return (
    <form onSubmit={handleSubmit(onSave)} className="space-y-3">
      <h5 className="text-sm font-semibold text-gray-700">
        {hasSources ? 'Override the suggested price' : 'No independent pricing found'}
      </h5>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        <FormField label={priceLabel} htmlFor={`manual-price-${line.id}`} required error={errors.manual_unit_price?.message}>
          <Input id={`manual-price-${line.id}`} type="number" step="0.01" min="0" hasError={!!errors.manual_unit_price}
            {...register('manual_unit_price', {
              valueAsNumber: true,
              validate: (v) => (Number.isFinite(v) && v > 0) || 'Enter a price greater than zero',
            })} />
        </FormField>
        <div className="md:col-span-2">
          <FormField label={noteLabel} htmlFor={`manual-note-${line.id}`} required error={errors.manual_note?.message}>
            <Input id={`manual-note-${line.id}`} hasError={!!errors.manual_note}
              {...register('manual_note', { validate: (v) => !!v?.trim() || noteError })} />
          </FormField>
        </div>
      </div>
      <div className="flex justify-end gap-2">
        {hasManual && (
          <Button type="button" variant="ghost" size="sm" onClick={() => onClear()} disabled={isSubmitting}>
            {hasSources ? 'Clear override' : 'Clear price'}
          </Button>
        )}
        <Button type="submit" variant="secondary" size="sm" disabled={isSubmitting}>
          {hasSources ? 'Apply override' : 'Save price'}
        </Button>
      </div>
    </form>
  );
}
