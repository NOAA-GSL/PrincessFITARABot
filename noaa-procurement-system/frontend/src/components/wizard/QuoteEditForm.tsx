import { useForm, useFieldArray } from 'react-hook-form';
import { Trash2, Plus } from 'lucide-react';
import { Input } from '@/components/ui/Input';
import { Textarea } from '@/components/ui/Textarea';
import { FormField } from '@/components/ui/FormField';
import { Button } from '@/components/ui/Button';
import type { ExtractedQuoteData } from '@/types';

interface QuoteEditFormProps {
  initial?: ExtractedQuoteData | null;
  onSave: (data: ExtractedQuoteData) => void | Promise<void>;
  onCancel: () => void;
  isSubmitting?: boolean;
}

const empty: ExtractedQuoteData = {
  quote_number: null,
  vendor_name: null,
  product_name: null,
  product_description: null,
  quote_date: null,
  valid_until: null,
  total_amount: null,
  currency: 'USD',
  line_items: [],
  period_start: null,
  period_end: null,
  terms_and_conditions: null,
  confidence_score: 1.0,
  raw_text: null,
};

export function QuoteEditForm({ initial, onSave, onCancel, isSubmitting }: QuoteEditFormProps) {
  const { register, control, handleSubmit } = useForm<ExtractedQuoteData>({
    defaultValues: { ...empty, ...(initial ?? {}) },
  });
  const { fields, append, remove } = useFieldArray({ control, name: 'line_items' });

  return (
    <form
      onSubmit={handleSubmit((values) => onSave({ ...values, confidence_score: 1.0 }))}
      className="space-y-4 p-4 bg-gray-50 rounded-md"
    >
      <div className="grid grid-cols-2 gap-3">
        <FormField label="Vendor" htmlFor="vendor_name"><Input id="vendor_name" {...register('vendor_name')} /></FormField>
        <FormField label="Quote number" htmlFor="quote_number"><Input id="quote_number" {...register('quote_number')} /></FormField>
        <FormField label="Quote date" htmlFor="quote_date"><Input id="quote_date" type="date" {...register('quote_date')} /></FormField>
        <FormField label="Valid until" htmlFor="valid_until"><Input id="valid_until" type="date" {...register('valid_until')} /></FormField>
        <FormField label="Period start" htmlFor="period_start"><Input id="period_start" type="date" {...register('period_start')} /></FormField>
        <FormField label="Period end" htmlFor="period_end"><Input id="period_end" type="date" {...register('period_end')} /></FormField>
        <FormField label="Total amount" htmlFor="total_amount"><Input id="total_amount" type="number" step="0.01" {...register('total_amount', { valueAsNumber: true })} /></FormField>
        <FormField label="Currency" htmlFor="currency"><Input id="currency" {...register('currency')} /></FormField>
      </div>

      <div>
        <div className="flex items-center justify-between mb-2">
          <h4 className="text-sm font-semibold text-gray-700">Line items</h4>
          <Button type="button" variant="secondary" size="sm" onClick={() => append({ description: '', quantity: 1, unit_price: 0, total: 0 })}>
            <Plus className="h-3 w-3 mr-1" /> Add row
          </Button>
        </div>
        <table className="min-w-full text-sm">
          <thead>
            <tr className="text-xs uppercase text-gray-500">
              <th className="text-left py-1">Description</th>
              <th className="text-left py-1">Part #</th>
              <th className="text-left py-1 w-20">Qty</th>
              <th className="text-left py-1 w-28">Unit price</th>
              <th className="text-left py-1 w-28">Total</th>
              <th className="w-8"></th>
            </tr>
          </thead>
          <tbody>
            {fields.map((field, idx) => (
              <tr key={field.id}>
                <td className="pr-2 py-1"><Input {...register(`line_items.${idx}.description` as const)} /></td>
                <td className="pr-2 py-1"><Input {...register(`line_items.${idx}.part_number` as const)} /></td>
                <td className="pr-2 py-1"><Input type="number" {...register(`line_items.${idx}.quantity` as const, { valueAsNumber: true })} /></td>
                <td className="pr-2 py-1"><Input type="number" step="0.01" {...register(`line_items.${idx}.unit_price` as const, { valueAsNumber: true })} /></td>
                <td className="pr-2 py-1"><Input type="number" step="0.01" {...register(`line_items.${idx}.total` as const, { valueAsNumber: true })} /></td>
                <td><button type="button" aria-label="Remove" className="text-gray-400 hover:text-red-600" onClick={() => remove(idx)}><Trash2 className="h-4 w-4" /></button></td>
              </tr>
            ))}
            {fields.length === 0 && (
              <tr><td colSpan={6} className="py-4 text-center text-xs text-gray-500">No line items. Click "Add row" to start.</td></tr>
            )}
          </tbody>
        </table>
      </div>

      <FormField label="Terms and conditions" htmlFor="terms_and_conditions">
        <Textarea id="terms_and_conditions" rows={3} {...register('terms_and_conditions')} />
      </FormField>

      <div className="flex justify-end gap-2 pt-2">
        <Button type="button" variant="ghost" onClick={onCancel}>Cancel</Button>
        <Button type="submit" disabled={isSubmitting}>Save</Button>
      </div>
    </form>
  );
}
