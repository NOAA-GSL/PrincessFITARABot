import { useMemo, useRef, useState } from 'react';
import { useForm } from 'react-hook-form';
import { ChevronDown, ChevronUp, RefreshCw, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { FormField } from '@/components/ui/FormField';
import { Spinner } from '@/components/ui/Spinner';
import { ManualPriceForm } from './ManualPriceForm';
import { LineSources } from './LineSources';
import {
  BASIS_LABELS, canSearchAgain, isQuotePriced, isResearchTarget, validateQuantity,
} from '@/lib/estimate';
import { formatCurrency } from '@/lib/format';
import { toast } from '@/lib/toast';
import type { EstimateMutations } from '@/hooks/useEstimate';
import type { EstimateLine, EstimateLineInput, EstimateResponse, PriceBasis } from '@/types';

interface EstimateLineRowProps {
  line: EstimateLine;
  mutations: EstimateMutations;
  /** True when the backend can research prices itself (agent mode). */
  researchAvailable?: boolean;
}

const BASIS_CLASSES: Record<PriceBasis, string> = {
  median: 'bg-green-100 text-green-800',
  override: 'bg-amber-100 text-amber-800',
  unsourced: 'bg-amber-100 text-amber-800',
  vendor_quote: 'bg-amber-100 text-amber-800',
};

export function EstimateLineRow({ line, mutations, researchAvailable = false }: EstimateLineRowProps) {
  const [expanded, setExpanded] = useState(false);
  const toggleRef = useRef<HTMLButtonElement>(null);

  // `values` keeps the form in step with the line when it changes from outside
  // this row (a refetch, another tab) without discarding what the user is typing.
  const itemValues = useMemo<EstimateLineInput>(() => ({
    description: line.description,
    part_number: line.part_number ?? '',
    manufacturer: line.manufacturer ?? '',
    quantity: line.quantity,
  }), [line.description, line.part_number, line.manufacturer, line.quantity]);
  const item = useForm<EstimateLineInput>({
    values: itemValues,
    resetOptions: { keepDirtyValues: true },
  });
  const researching = line.research_status === 'running';
  const quotePriced = isQuotePriced(line);
  const sourcePrices = line.sources.map((s) => s.unit_price);
  // Edits made while a save is in flight would be dropped when it lands.
  const itemLocked = mutations.updateLine.isPending;

  const busy =
    mutations.updateLine.isPending || mutations.addSource.isPending ||
    mutations.updateSource.isPending || mutations.deleteSource.isPending ||
    mutations.deleteLine.isPending || mutations.applyQuotePrices.isPending ||
    mutations.removeQuotePrice.isPending;

  async function saveItem(values: EstimateLineInput) {
    const data = {
      description: values.description,
      part_number: values.part_number?.trim() || null,
      manufacturer: values.manufacturer?.trim() || null,
      quantity: values.quantity,
    };
    // What the item is, as opposed to how many of it: prices depend on these.
    const identityChanged =
      data.description !== line.description ||
      data.part_number !== (line.part_number ?? null) ||
      data.manufacturer !== (line.manufacturer ?? null);
    const hadAgentSources = line.sources.some((s) => s.found_by === 'agent');
    const hadQuotePrice = quotePriced;

    let saved: EstimateResponse;
    try {
      saved = await mutations.updateLine.mutateAsync({ lineId: line.id, data });
    } catch {
      return; // toast handled globally
    }
    // reset() inherits resetOptions, and keepDirtyValues would leave the
    // saved fields dirty, so they would stop following the line.
    item.reset(values, { keepDirtyValues: false });
    toast.success('Item saved');

    const after = saved.lines.find((l) => l.id === line.id);
    if (!identityChanged || !after) return;
    // The backend drops agent-found sources when the part number changes.
    const agentSourcesRemoved = hadAgentSources && !after.sources.some((s) => s.found_by === 'agent');
    // The quote's price goes with it too: it stood for an item that is no
    // longer the one on the line.
    const quotePriceRemoved = hadQuotePrice && !isQuotePriced(after);
    // A line still priced from the quote is left alone, as the backend would.
    const researchAgain = researchAvailable && isResearchTarget(after);
    if (researchAgain) mutations.research.mutate({ line_ids: [line.id] });
    // A run that was already out when the edit landed researches the new
    // item itself, so the line is being researched again either way.
    const researchingAgain = researchAgain || after.research_status === 'running';
    if (agentSourcesRemoved) {
      toast.info(researchingAgain
        ? 'Prices found for the old part number were removed. Researching again.'
        : 'Prices found for the old part number were removed.');
    }
    if (quotePriceRemoved) {
      toast.info(researchingAgain
        ? 'The quote price was removed with the old part number. Researching again.'
        : 'The quote price was removed with the old part number.');
    }
  }

  function searchAgain() {
    // What the person clicked goes once research starts; keep focus on the row.
    toggleRef.current?.focus();
    mutations.research.mutate({ line_ids: [line.id], force: true });
  }

  // The quote price buttons remove themselves when they succeed. Focus moves
  // to the row's toggle then, and not before: a refused request leaves the
  // button, and focus, where they were.
  const focusToggle = () => toggleRef.current?.focus();

  return (
    <li className="border border-gray-200 rounded-md">
      {/* Wraps where the actions do not fit beside the description. */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <div className="flex-1 min-w-40">
          <p className="text-sm font-medium text-gray-900 truncate">{line.description}</p>
          <p className="text-xs text-gray-500">
            {line.part_number ? `Part # ${line.part_number} · ` : ''}Qty {line.quantity}
          </p>
        </div>
        <div className="text-right">
          {researching ? (
            <p className="flex items-center justify-end gap-2 text-sm text-gray-600" role="status">
              <Spinner className="h-4 w-4" /> Researching...
            </p>
          ) : (
            <p className="text-sm text-gray-900">
              {line.priced ? `${formatCurrency(line.selected_unit_price)} each` : 'Not priced'}
            </p>
          )}
          {line.price_basis && (
            <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${BASIS_CLASSES[line.price_basis]}`}>
              {BASIS_LABELS[line.price_basis]}
            </span>
          )}
          {line.sources_disagree && (
            <span className="ml-1 inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-amber-100 text-amber-800">
              Sources disagree
            </span>
          )}
        </div>
        {researchAvailable && canSearchAgain(line) && (
          <Button
            variant="ghost" size="sm" disabled={mutations.research.isPending}
            className="shrink-0 whitespace-nowrap"
            aria-label={`Search again for ${line.description}`}
            onClick={searchAgain}
          >
            <RefreshCw className="h-4 w-4 mr-1" aria-hidden /> Search again
          </Button>
        )}
        {line.quote_price_offer != null && (
          <Button
            // A search just asked for is about to withdraw the offer.
            variant="secondary" size="sm" disabled={busy || mutations.research.isPending}
            className="shrink-0 whitespace-nowrap"
            aria-label={`Use the quote price (${formatCurrency(line.quote_price_offer)}) for ${line.description}`}
            onClick={() => mutations.applyQuotePrices.mutate([line.id], { onSuccess: focusToggle })}
          >
            Use the quote price ({formatCurrency(line.quote_price_offer)})
          </Button>
        )}
        <Button
          ref={toggleRef}
          variant="ghost" size="sm"
          aria-expanded={expanded}
          aria-label={`${expanded ? 'Hide' : 'Show'} details for ${line.description}`}
          onClick={() => setExpanded((v) => !v)}
        >
          {expanded ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
        </Button>
      </div>

      {expanded && (
        <div className="border-t border-gray-200 px-4 py-4 space-y-6">
          {/* Item details */}
          <form className="space-y-3" onSubmit={item.handleSubmit(saveItem)}>
            <h5 className="text-sm font-semibold text-gray-700">Item</h5>
            <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
              <div className="md:col-span-2">
                <FormField label="Description" htmlFor={`desc-${line.id}`} required error={item.formState.errors.description?.message}>
                  <Input id={`desc-${line.id}`} readOnly={itemLocked} hasError={!!item.formState.errors.description}
                    {...item.register('description', { validate: (v) => !!v?.trim() || 'Description is required' })} />
                </FormField>
              </div>
              <FormField label="Part number" htmlFor={`part-${line.id}`}>
                <Input id={`part-${line.id}`} readOnly={itemLocked} {...item.register('part_number')} />
              </FormField>
              <FormField label="Quantity" htmlFor={`qty-${line.id}`} required error={item.formState.errors.quantity?.message}>
                <Input id={`qty-${line.id}`} type="number" min="1" step="1" readOnly={itemLocked} hasError={!!item.formState.errors.quantity}
                  {...item.register('quantity', {
                    valueAsNumber: true,
                    validate: validateQuantity,
                  })} />
              </FormField>
              <div className="md:col-span-2">
                <FormField label="Manufacturer" htmlFor={`mfr-${line.id}`}>
                  <Input id={`mfr-${line.id}`} readOnly={itemLocked} {...item.register('manufacturer')} />
                </FormField>
              </div>
            </div>
            <div className="flex justify-end">
              <Button type="submit" variant="secondary" size="sm" disabled={busy}>Save item</Button>
            </div>
          </form>

          <LineSources line={line} mutations={mutations} busy={busy} />

          {/* Price */}
          <div className="space-y-3">
            {quotePriced && (
              <div className="flex items-start justify-between gap-3 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800">
                <p role="status">
                  Priced from the vendor quote because research found no independent price.
                  The IGCE will say so.
                  {/* A later search that failed is otherwise reported nowhere on this line. */}
                  {line.research_status === 'failed' &&
                    ` ${line.research_note || 'The last search failed'}. The quote price stands.`}
                </p>
                <Button
                  variant="secondary" size="sm" disabled={busy}
                  aria-label={`Remove quote price for ${line.description}`}
                  onClick={() => mutations.removeQuotePrice.mutate(line.id, { onSuccess: focusToggle })}
                >
                  Remove quote price
                </Button>
              </div>
            )}
            {line.sources_disagree && sourcePrices.length > 0 && (
              // The median of prices this far apart is likely wrong: one of the
              // sources is probably for a different item.
              <p className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800" role="status">
                These sources differ widely (lowest {formatCurrency(Math.min(...sourcePrices))},
                highest {formatCurrency(Math.max(...sourcePrices))}). Check that each one is for
                this exact item, and remove any that are not.
              </p>
            )}
            {line.sources.length > 0 && (
              <p className="text-sm text-gray-700">
                Suggested price (median of {line.sources.length === 1 ? '1 source' : `${line.sources.length} sources`}):{' '}
                <span className="font-medium">{formatCurrency(line.suggested_unit_price)}</span>
              </p>
            )}
            {researching ? (
              // The form below resets when sources arrive, which would lose a
              // price typed while the agent was still looking.
              <p className="text-sm text-gray-500">You can set a price once research finishes.</p>
            ) : (
              <ManualPriceForm
                // Remount when the stored manual values change so the inputs reset.
                key={`${line.manual_unit_price ?? ''}|${line.manual_note ?? ''}|${line.sources.length > 0}`}
                line={line}
                isSubmitting={mutations.updateLine.isPending}
                onSave={(values) =>
                  mutations.updateLine.mutateAsync({ lineId: line.id, data: values })
                    .then(
                      () => {
                        // The backend drops a quote price when a price is entered by hand.
                        if (quotePriced) toast.info('The quote price was replaced by the price you entered.');
                      },
                      () => { /* toast handled globally */ },
                    )}
                onClear={() =>
                  mutations.updateLine.mutateAsync({
                    lineId: line.id, data: { manual_unit_price: null, manual_note: null },
                  }).then(() => undefined, () => { /* toast handled globally */ })}
              />
            )}
          </div>

          <div className="flex justify-end border-t border-gray-100 pt-3">
            <Button
              variant="ghost" size="sm" disabled={busy}
              className="text-red-700"
              onClick={() => {
                if (!window.confirm(`Remove "${line.description}" from the estimate?`)) return;
                mutations.deleteLine.mutate(line.id);
              }}
            >
              <Trash2 className="h-4 w-4 mr-1" /> Remove line
            </Button>
          </div>
        </div>
      )}
    </li>
  );
}
