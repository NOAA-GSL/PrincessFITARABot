import { useForm } from 'react-hook-form';
import { CheckCircle2, AlertTriangle, Plus } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { FormField } from '@/components/ui/FormField';
import { Skeleton } from '@/components/ui/Skeleton';
import { EstimateLineRow } from './EstimateLineRow';
import { useEstimate, useEstimateMutations } from '@/hooks/useEstimate';
import { formatCurrency } from '@/lib/format';
import type { EstimateLineInput } from '@/types';

interface EstimateEditorProps {
  intakeId: string;
  /** The intake's linked quote, if any. Enables "Reset from quote". */
  quoteId?: string | null;
}

/**
 * Editor for an intake's independent cost estimate. Shared by the wizard's
 * Estimate step and the quick-start review screen. Quote prices are never
 * shown here: the estimate must stand on its own sources.
 */
export function EstimateEditor({ intakeId, quoteId }: EstimateEditorProps) {
  const estimateQuery = useEstimate(intakeId);
  const mutations = useEstimateMutations(intakeId);
  const newLine = useForm<EstimateLineInput>({
    defaultValues: { description: '', part_number: '', quantity: 1 },
  });

  if (estimateQuery.isLoading) {
    return (
      <div className="space-y-2">
        <Skeleton className="h-16 w-full" />
        <Skeleton className="h-16 w-full" />
      </div>
    );
  }
  if (estimateQuery.data === undefined) {
    return (
      <div className="flex items-center gap-3 text-sm text-red-700" role="alert">
        Couldn't load the estimate.
        <Button variant="secondary" size="sm" onClick={() => estimateQuery.refetch()}>Retry</Button>
      </div>
    );
  }
  const estimate = estimateQuery.data;
  if (!estimate) {
    return <p className="text-sm text-gray-500">No estimate yet for this procurement.</p>;
  }

  const sourcedCount = estimate.lines.filter((l) => l.sources.length > 0).length;

  async function handleAddLine(values: EstimateLineInput) {
    try {
      await mutations.addLine.mutateAsync({
        description: values.description,
        part_number: values.part_number?.trim() || null,
        quantity: values.quantity,
      });
      newLine.reset();
    } catch { /* toast handled globally */ }
  }

  function handleReset() {
    if (!quoteId) return;
    if (!window.confirm(
      'Reset the estimate from the quote? All lines are replaced with the quote items and every source you entered is discarded.',
    )) return;
    mutations.seed.mutate({ quote_id: quoteId, replace: true });
  }

  return (
    <div className="space-y-4">
      <p className="text-sm text-gray-600">
        Price each line from independent market research, such as GSA Advantage, manufacturer list
        prices, or prior purchases. A vendor quote cannot be the basis for the estimate.
      </p>
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-md bg-gray-50 px-4 py-3">
        <dl className="flex flex-wrap gap-x-8 gap-y-2 text-sm">
          <div>
            <dt className="text-gray-500">Base-year total</dt>
            <dd className="text-lg font-semibold text-gray-900" data-testid="estimate-total">
              {formatCurrency(estimate.base_year_total)}
            </dd>
          </div>
          <div>
            <dt className="text-gray-500">Lines with a cited source</dt>
            <dd className="text-lg font-semibold text-gray-900">{sourcedCount} of {estimate.lines.length}</dd>
          </div>
        </dl>
        {estimate.ready ? (
          <p className="flex items-center gap-2 text-sm text-green-700" role="status">
            <CheckCircle2 className="h-4 w-4" aria-hidden /> Estimate is ready.
          </p>
        ) : (
          <p className="flex items-center gap-2 text-sm text-amber-700" role="status">
            <AlertTriangle className="h-4 w-4" aria-hidden />
            {estimate.lines.length === 0
              ? 'Add at least one line.'
              : 'Every line needs a cited source, or a price with a reason.'}
          </p>
        )}
      </div>

      {estimate.lines.length === 0 ? (
        <p className="text-sm text-gray-500">No lines yet. Add the items being procured below.</p>
      ) : (
        <ul className="space-y-2" aria-label="Estimate lines">
          {estimate.lines.map((line) => (
            <EstimateLineRow key={line.id} line={line} mutations={mutations} />
          ))}
        </ul>
      )}

      <form onSubmit={newLine.handleSubmit(handleAddLine)} className="rounded-md border border-dashed border-gray-300 p-4 space-y-3">
        <h4 className="text-sm font-semibold text-gray-700">Add a line</h4>
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <div className="md:col-span-2">
            <FormField label="Description" htmlFor="new-line-description" required error={newLine.formState.errors.description?.message}>
              <Input id="new-line-description" hasError={!!newLine.formState.errors.description}
                {...newLine.register('description', { validate: (v) => !!v?.trim() || 'Description is required' })} />
            </FormField>
          </div>
          <FormField label="Part number" htmlFor="new-line-part">
            <Input id="new-line-part" {...newLine.register('part_number')} />
          </FormField>
          <FormField label="Quantity" htmlFor="new-line-quantity" required error={newLine.formState.errors.quantity?.message}>
            <Input id="new-line-quantity" type="number" min="1" step="1"
              {...newLine.register('quantity', {
                valueAsNumber: true,
                validate: (v) => (Number.isInteger(v) && v >= 1) || 'Quantity must be a whole number of at least 1',
              })} />
          </FormField>
        </div>
        <div className="flex items-center justify-between">
          <Button
            type="button" variant="ghost" size="sm"
            disabled={!quoteId || mutations.seed.isPending}
            title={quoteId ? undefined : 'No quote is linked to this procurement'}
            onClick={handleReset}
          >
            Reset from quote
          </Button>
          <Button type="submit" variant="secondary" size="sm" disabled={mutations.addLine.isPending}>
            <Plus className="h-4 w-4 mr-1" /> Add line
          </Button>
        </div>
      </form>
    </div>
  );
}
