import { useState } from 'react';
import { Button } from '@/components/ui/Button';
import { SourceForm } from './SourceForm';
import { isQuotePriced, sourceTypeLabel } from '@/lib/estimate';
import { formatCurrency } from '@/lib/format';
import { toast } from '@/lib/toast';
import type { EstimateMutations } from '@/hooks/useEstimate';
import type { EstimateLine } from '@/types';

interface LineSourcesProps {
  line: EstimateLine;
  mutations: EstimateMutations;
  /** True while any change to this line is being saved. */
  busy: boolean;
}

/** A line's price sources: what research found, and what the person added. */
export function LineSources({ line, mutations, busy }: LineSourcesProps) {
  const [addingSource, setAddingSource] = useState(false);
  const [editingSourceId, setEditingSourceId] = useState<string | null>(null);

  const hasManualPrice = line.manual_unit_price != null;
  const researching = line.research_status === 'running';
  const quotePriced = isQuotePriced(line);
  const hasOwnSource = line.sources.some((s) => s.found_by === 'user');
  // Research ended without pricing the line: say so and offer another go.
  const researchCameUpShort =
    (line.research_status === 'failed' || line.research_status === 'done') &&
    line.sources.length === 0 && !hasManualPrice && !quotePriced && !!line.research_note;

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h5 className="text-sm font-semibold text-gray-700">Price sources</h5>
        {!addingSource && (
          <Button variant="secondary" size="sm" onClick={() => setAddingSource(true)}>Add source</Button>
        )}
      </div>
      {researchCameUpShort && (
        <p className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800" role="status">
          {line.research_status === 'failed' ? `${line.research_note}. ` : 'The agent found no independent pricing for this item. '}
          {line.quote_price_offer != null
            ? 'Add a source, enter a price with a reason, or use the quote price.'
            : 'Add a source, or enter a price with a reason.'}
        </p>
      )}
      {line.sources.length === 0 && !addingSource && !researchCameUpShort && !researching && !quotePriced && (
        <p className="text-sm text-gray-500">No sources yet. Add at least one independent source for this item.</p>
      )}
      {line.research_note && !researching && !hasManualPrice && !hasOwnSource &&
        line.sources.some((s) => s.found_by === 'agent') && (
        // Why the last search left the agent's earlier findings as they were:
        // it found nothing new, or it failed. A note left over from before the
        // person priced the line themselves is not shown.
        <p className="text-xs text-gray-500">{line.research_note}.</p>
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
                  {source.priced_product && (
                    <p className="text-xs text-amber-800">
                      Price of &ldquo;{source.priced_product}&rdquo;, a product chosen to fit the description.
                      Check that it is the item wanted.
                    </p>
                  )}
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
              // The backend replaces a price taken from the quote as well.
              if (quotePriced) toast.info('The quote price was replaced by the new source.');
            } catch { /* toast handled globally */ }
          }}
        />
      )}
    </div>
  );
}
