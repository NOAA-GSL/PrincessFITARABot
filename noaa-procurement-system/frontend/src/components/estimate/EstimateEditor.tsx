import { useRef } from 'react';
import { useForm } from 'react-hook-form';
import { CheckCircle2, AlertTriangle, Plus, Search } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { FormField } from '@/components/ui/FormField';
import { Skeleton } from '@/components/ui/Skeleton';
import { Spinner } from '@/components/ui/Spinner';
import { EstimateLineRow } from './EstimateLineRow';
import { useEstimate, useEstimateIsSaving, useEstimateMutations } from '@/hooks/useEstimate';
import { useHealth } from '@/hooks/useHealth';
import { useQuote } from '@/hooks/useQuotes';
import {
  isQuotePriced, isResearchTarget, isResearching, linesPhrase, quoteOfferLines, researchComparison,
  researchDifferencePhrase, validateQuantity,
} from '@/lib/estimate';
import { formatCurrency } from '@/lib/format';
import { toast } from '@/lib/toast';
import type { EstimateLineInput } from '@/types';

interface EstimateEditorProps {
  intakeId: string;
  /** The intake's linked quote, if any. Enables "Reset from quote". */
  quoteId?: string | null;
}

/**
 * Editor for an intake's independent cost estimate. Shared by the wizard's
 * Estimate step and the quick-start review screen. The estimate stands on its
 * own sources: a quote price is shown only as an offer on a line research
 * could not price, and a line that takes it is labelled as priced from the quote.
 */
export function EstimateEditor({ intakeId, quoteId }: EstimateEditorProps) {
  const estimateQuery = useEstimate(intakeId);
  const mutations = useEstimateMutations(intakeId);
  const health = useHealth();
  // The quote the lines were seeded from, which quote_item_index points into.
  const seededQuote = useQuote(estimateQuery.data?.seeded_from_quote_id ?? undefined);
  const saving = useEstimateIsSaving(intakeId);
  // Where focus goes when the bulk quote button removes itself.
  const summaryRef = useRef<HTMLDivElement>(null);
  const researchAvailable = health.data?.research_mode === 'agent';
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
  const researchingCount = estimate.lines.filter((l) => l.research_status === 'running').length;
  const disagreeingCount = estimate.lines.filter((l) => l.sources_disagree).length;
  const research = researchComparison(estimate, seededQuote.data?.extracted_data);
  const allMatched = research.matchedCount === research.researchedCount;
  // The lines "Research prices" would act on.
  const researchableCount = estimate.lines.filter(isResearchTarget).length;
  const offerCount = quoteOfferLines(estimate).length;
  const quotePricedCount = estimate.lines.filter(isQuotePriced).length;

  function handleApplyQuotePrices() {
    mutations.applyQuotePrices.mutate(null, {
      onSuccess: (saved) => {
        // Count what the backend priced: an offer on screen at the click may
        // have gone by the time the request arrived.
        const applied = saved.lines.filter(isQuotePriced).length - quotePricedCount;
        if (applied > 0) {
          toast.info(`${linesPhrase(applied)} priced from the vendor quote. The IGCE will say so.`);
        }
        // The button goes once nothing is on offer; keep focus in the summary.
        if (quoteOfferLines(saved).length === 0) summaryRef.current?.focus();
      },
    });
  }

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
      researchAvailable
        ? 'Reset the estimate from the quote? All lines are replaced with the quote items, every source is discarded, and prices are researched again.'
        : 'Reset the estimate from the quote? All lines are replaced with the quote items and every source you entered is discarded.',
    )) return;
    mutations.seed.mutate({ quote_id: quoteId, replace: true });
  }

  return (
    <div className="space-y-4">
      {/* Which wording applies is not known until the health check answers. */}
      {!health.isPending && (
        <p className="text-sm text-gray-600">
          {researchAvailable
            ? 'Prices are researched automatically from independent sources such as GSA Advantage, manufacturer list prices and commercial catalogs. Check each source before you generate; the agent reads prices from search results and can get one wrong. Where research finds no independent price for a line, you can use the quote\'s price for that line, and the IGCE will say so.'
            : 'Price each line from independent market research, such as GSA Advantage, manufacturer list prices, or prior purchases. A vendor quote cannot be the basis for the estimate.'}
        </p>
      )}
      <div
        ref={summaryRef} tabIndex={-1} role="group" aria-label="Estimate summary"
        className="flex flex-wrap items-center justify-between gap-4 rounded-md bg-gray-50 px-4 py-3"
      >
        <dl className="flex flex-wrap gap-x-8 gap-y-2 text-sm">
          <div>
            <dt className="text-gray-500">Base-year total</dt>
            <dd className="text-lg font-semibold text-gray-900" data-testid="estimate-total">
              {formatCurrency(estimate.base_year_total)}
            </dd>
          </div>
          {research.researchTotal !== null && (
            <div>
              <dt className="text-gray-500">Independent research total</dt>
              <dd className="text-lg font-semibold text-gray-900" data-testid="research-total">
                {formatCurrency(research.researchTotal)}
              </dd>
              <dd className="text-xs text-gray-500">Covers {research.researchedCount} of {linesPhrase(research.lineCount)}</dd>
            </div>
          )}
          {research.matchedCount > 0 && (
            <div>
              <dt className="text-gray-500">
                {allMatched ? 'Quote, same lines' : `Quote, same ${linesPhrase(research.matchedCount)}`}
              </dt>
              <dd className="text-lg font-semibold text-gray-900" data-testid="research-quote-total">
                {formatCurrency(research.matchedQuote)}
              </dd>
              <dd className="text-xs text-gray-500">
                {researchDifferencePhrase(research.matchedResearch, research.matchedQuote)}
                {allMatched ? '' : ' on those lines'}
              </dd>
            </div>
          )}
          <div>
            <dt className="text-gray-500">Lines with a cited source</dt>
            <dd className="text-lg font-semibold text-gray-900">{sourcedCount} of {estimate.lines.length}</dd>
          </div>
        </dl>
        <div className="flex flex-col items-end gap-2">
          {isResearching(estimate) ? (
            <p className="flex items-center gap-2 text-sm text-gray-700" role="status">
              <Spinner className="h-4 w-4" />
              Researching prices for {linesPhrase(researchingCount)}...
              {estimateQuery.isError && (
                <span className="text-amber-700">Can't reach the server. Retrying.</span>
              )}
            </p>
          ) : estimate.ready ? (
            <p className="flex items-center gap-2 text-sm text-green-700" role="status">
              <CheckCircle2 className="h-4 w-4" aria-hidden /> Estimate is ready.
            </p>
          ) : (
            <p className="flex items-center gap-2 text-sm text-amber-700" role="status">
              <AlertTriangle className="h-4 w-4" aria-hidden />
              {estimate.lines.length === 0
                ? 'Add at least one line.'
                : `Every line needs a cited source, or a price with a reason.${
                  offerCount > 0 ? ' Where research found nothing, you can use the quote price.' : ''}`}
            </p>
          )}
          {/* A warning only: whether the estimate is ready is still the backend's call. */}
          {disagreeingCount > 0 && (
            <p className="flex items-center gap-2 text-sm text-amber-700">
              <AlertTriangle className="h-4 w-4" aria-hidden />
              {disagreeingCount === 1
                ? '1 line has sources that differ widely. Check it before you generate.'
                : `${disagreeingCount} lines have sources that differ widely. Check them before you generate.`}
            </p>
          )}
          {/* Shown wherever lines are priced from the quote, so it is no surprise on the IGCE. */}
          {quotePricedCount > 0 && (
            <p className="flex items-center gap-2 text-sm text-amber-700" role="status">
              <AlertTriangle className="h-4 w-4" aria-hidden />
              {quotePricedCount === 1 ? '1 line is' : `${quotePricedCount} lines are`} priced from
              the vendor quote. The IGCE will say so.
            </p>
          )}
          {researchAvailable && (
            <Button
              variant="secondary" size="sm"
              disabled={researchableCount === 0 || researchingCount > 0 || mutations.research.isPending}
              onClick={() => mutations.research.mutate({})}
            >
              <Search className="h-4 w-4 mr-1" /> Research prices
            </Button>
          )}
          {offerCount > 0 && (
            <Button
              variant="secondary" size="sm"
              disabled={researchingCount > 0 || saving}
              onClick={handleApplyQuotePrices}
            >
              Use quote prices for {linesPhrase(offerCount)}
            </Button>
          )}
        </div>
      </div>

      {estimate.lines.length === 0 ? (
        <p className="text-sm text-gray-500">No lines yet. Add the items being procured below.</p>
      ) : (
        <ul className="space-y-2" aria-label="Estimate lines">
          {estimate.lines.map((line) => (
            <EstimateLineRow key={line.id} line={line} mutations={mutations} researchAvailable={researchAvailable} />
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
                validate: validateQuantity,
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
