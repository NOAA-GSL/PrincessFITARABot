import { useMemo, useRef, useState } from 'react';
import { useForm } from 'react-hook-form';
import { ChevronDown, ChevronUp, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { FormField } from '@/components/ui/FormField';
import { Spinner } from '@/components/ui/Spinner';
import { SourceForm } from './SourceForm';
import { ManualPriceForm } from './ManualPriceForm';
import { BASIS_LABELS, sourceTypeLabel, validateQuantity } from '@/lib/estimate';
import { formatCurrency } from '@/lib/format';
import { toast } from '@/lib/toast';
import type { EstimateMutations } from '@/hooks/useEstimate';
import type { EstimateLine, EstimateLineInput, EstimateResponse } from '@/types';

interface EstimateLineRowProps {
  line: EstimateLine;
  mutations: EstimateMutations;
  /** True when the backend can research prices itself (agent mode). */
  researchAvailable?: boolean;
}

const BASIS_CLASSES: Record<string, string> = {
  median: 'bg-green-100 text-green-800',
  override: 'bg-amber-100 text-amber-800',
  unsourced: 'bg-amber-100 text-amber-800',
};

export function EstimateLineRow({ line, mutations, researchAvailable = false }: EstimateLineRowProps) {
  const [expanded, setExpanded] = useState(false);
  const [addingSource, setAddingSource] = useState(false);
  const [editingSourceId, setEditingSourceId] = useState<string | null>(null);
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
  const hasManualPrice = line.manual_unit_price != null;
  const researching = line.research_status === 'running';
  const sourcePrices = line.sources.map((s) => s.unit_price);
  // Research ended without pricing the line: say so and offer another go.
  const researchCameUpShort =
    (line.research_status === 'failed' || line.research_status === 'done') &&
    line.sources.length === 0 && !hasManualPrice && !!line.research_note;
  // Edits made while a save is in flight would be dropped when it lands.
  const itemLocked = mutations.updateLine.isPending;

  const busy =
    mutations.updateLine.isPending || mutations.addSource.isPending ||
    mutations.updateSource.isPending || mutations.deleteSource.isPending ||
    mutations.deleteLine.isPending;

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
    const researchAgain =
      researchAvailable && after.sources.length === 0 &&
      after.manual_unit_price == null && after.research_status !== 'running';
    if (researchAgain) mutations.research.mutate({ line_ids: [line.id] });
    if (agentSourcesRemoved) {
      toast.info(researchAgain
        ? 'Prices found for the old part number were removed. Researching again.'
        : 'Prices found for the old part number were removed.');
    }
  }

  return (
    <li className="border border-gray-200 rounded-md">
      <div className="flex items-center gap-4 px-4 py-3">
        <div className="flex-1 min-w-0">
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

          {/* Sources */}
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <h5 className="text-sm font-semibold text-gray-700">Price sources</h5>
              {!addingSource && (
                <Button variant="secondary" size="sm" onClick={() => setAddingSource(true)}>Add source</Button>
              )}
            </div>
            {researchCameUpShort && (
              <div className="flex items-start justify-between gap-3 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800" role="status">
                <p>
                  {line.research_status === 'failed'
                    ? `${line.research_note}. Add a source, or enter a price with a reason.`
                    : 'The agent found no independent pricing for this item. Add a source, or enter a price with a reason.'}
                </p>
                {researchAvailable && (
                  <Button
                    variant="secondary" size="sm" disabled={mutations.research.isPending}
                    aria-label={`Try again for ${line.description}`}
                    onClick={() => {
                      // This notice goes once research starts; keep focus on the row.
                      toggleRef.current?.focus();
                      mutations.research.mutate({ line_ids: [line.id], force: true });
                    }}
                  >
                    Try again
                  </Button>
                )}
              </div>
            )}
            {line.sources.length === 0 && !addingSource && !researchCameUpShort && !researching && (
              <p className="text-sm text-gray-500">No sources yet. Add at least one independent source for this item.</p>
            )}
            <ul className="space-y-2">
              {line.sources.map((source) => (
                <li key={source.id} className="text-sm">
                  {editingSourceId === source.id ? (
                    <SourceForm
                      idPrefix={`src-${source.id}`}
                      initial={source}
                      isSubmitting={mutations.updateSource.isPending}
                      onCancel={() => setEditingSourceId(null)}
                      onSubmit={async (data) => {
                        try {
                          await mutations.updateSource.mutateAsync({ lineId: line.id, sourceId: source.id, data });
                          setEditingSourceId(null);
                        } catch { /* toast handled globally */ }
                      }}
                    />
                  ) : (
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <p className="text-gray-900">
                          {source.name} · {formatCurrency(source.unit_price)}
                          {source.found_by === 'agent' && (
                            <span className="ml-2 inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-blue-100 text-blue-800">
                              Found by agent
                            </span>
                          )}
                        </p>
                        <p className="text-xs text-gray-500 break-all">
                          {sourceTypeLabel(source.source_type)} · as of {source.as_of_date} ·{' '}
                          {/^https?:\/\//.test(source.reference)
                            ? <a href={source.reference} target="_blank" rel="noreferrer" className="text-noaa-blue underline">{source.reference}</a>
                            : source.reference}
                        </p>
                        {source.note && <p className="text-xs text-gray-500">{source.note}</p>}
                      </div>
                      <div className="flex gap-1 shrink-0">
                        <Button
                          variant="ghost" size="sm"
                          aria-label={`Edit source ${source.name}`}
                          onClick={() => setEditingSourceId(source.id)}
                        >
                          Edit
                        </Button>
                        <Button
                          variant="ghost" size="sm" disabled={busy}
                          aria-label={`Remove source ${source.name}`}
                          onClick={() => mutations.deleteSource.mutate(
                            { lineId: line.id, sourceId: source.id },
                            {
                              onSuccess: () => {
                                // The backend drops an override when its last source goes.
                                if (hasManualPrice && line.sources.length === 1) {
                                  toast.info('The override was removed along with its last source. Price this line again.');
                                }
                              },
                            },
                          )}
                        >
                          Remove
                        </Button>
                      </div>
                    </div>
                  )}
                </li>
              ))}
            </ul>
            {line.research_search_suggestions && line.sources.some((s) => s.found_by === 'agent') && (
              // Google requires its search suggestions to be shown with results
              // grounded in Google Search. The HTML is Google's, so it is kept in
              // a frame that cannot run scripts or touch this page. Its links
              // open in a new tab; the frame is too small to show a page.
              <iframe
                title="Google Search suggestions"
                srcDoc={`<base target="_blank">${line.research_search_suggestions}`}
                sandbox="allow-popups allow-popups-to-escape-sandbox"
                className="w-full h-14 border-0"
              />
            )}
            {addingSource && (
              <SourceForm
                idPrefix={`new-src-${line.id}`}
                isSubmitting={mutations.addSource.isPending}
                onCancel={() => setAddingSource(false)}
                onSubmit={async (source) => {
                  try {
                    await mutations.addSource.mutateAsync({ lineId: line.id, source });
                    setAddingSource(false);
                    // The backend replaces a price entered for lack of sources.
                    if (hasManualPrice && line.sources.length === 0) {
                      toast.info('The hand-entered price was replaced by the new source.');
                    }
                  } catch { /* toast handled globally */ }
                }}
              />
            )}
          </div>

          {/* Price */}
          <div className="space-y-3">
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
                    .then(() => undefined, () => { /* toast handled globally */ })}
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
