import { useForm } from 'react-hook-form';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { FormField } from '@/components/ui/FormField';
import { Button } from '@/components/ui/Button';
import { SOURCE_TYPES, todayIso } from '@/lib/estimate';
import type { PriceSource, PriceSourceInput } from '@/types';

interface SourceFormProps {
  /** Prefix for input ids so several forms can be on screen at once. */
  idPrefix: string;
  initial?: PriceSource;
  onSubmit: (source: PriceSourceInput) => void | Promise<void>;
  onCancel: () => void;
  isSubmitting?: boolean;
}

export function SourceForm({ idPrefix, initial, onSubmit, onCancel, isSubmitting }: SourceFormProps) {
  const { register, handleSubmit, formState: { errors } } = useForm<PriceSourceInput>({
    defaultValues: {
      source_type: initial?.source_type ?? 'gsa_advantage',
      name: initial?.name ?? '',
      reference: initial?.reference ?? '',
      unit_price: initial?.unit_price,
      as_of_date: initial?.as_of_date ?? todayIso(),
      note: initial?.note ?? '',
    },
  });

  return (
    <form
      onSubmit={handleSubmit((values) => onSubmit({ ...values, note: values.note?.trim() || null }))}
      className="space-y-3 p-3 bg-gray-50 rounded-md"
    >
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <FormField label="Source type" htmlFor={`${idPrefix}-type`} required>
          <Select id={`${idPrefix}-type`} {...register('source_type')}>
            {SOURCE_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </Select>
        </FormField>
        <FormField label="Source name" htmlFor={`${idPrefix}-name`} required error={errors.name?.message}>
          <Input id={`${idPrefix}-name`} hasError={!!errors.name}
            {...register('name', { validate: (v) => !!v?.trim() || 'Source name is required' })} />
        </FormField>
        <FormField
          label="Link or reference" htmlFor={`${idPrefix}-ref`} required error={errors.reference?.message}
          helpText="A URL, catalog page, or document reference someone else could check."
        >
          <Input id={`${idPrefix}-ref`} hasError={!!errors.reference}
            {...register('reference', { validate: (v) => !!v?.trim() || 'A link or reference is required' })} />
        </FormField>
        <FormField label="Unit price" htmlFor={`${idPrefix}-price`} required error={errors.unit_price?.message}>
          <Input id={`${idPrefix}-price`} type="number" step="0.01" min="0" hasError={!!errors.unit_price}
            {...register('unit_price', {
              valueAsNumber: true,
              validate: (v) => (Number.isFinite(v) && v > 0) || 'Enter a price greater than zero',
            })} />
        </FormField>
        <FormField label="Price as of" htmlFor={`${idPrefix}-date`} required error={errors.as_of_date?.message}>
          <Input id={`${idPrefix}-date`} type="date" hasError={!!errors.as_of_date}
            {...register('as_of_date', { required: 'Date is required' })} />
        </FormField>
        <FormField label="Note" htmlFor={`${idPrefix}-note`}>
          <Input id={`${idPrefix}-note`} {...register('note')} />
        </FormField>
      </div>
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" size="sm" onClick={onCancel}>Cancel</Button>
        <Button type="submit" size="sm" disabled={isSubmitting}>
          {initial ? 'Save source' : 'Add source'}
        </Button>
      </div>
    </form>
  );
}
