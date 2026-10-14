import type { EstimateLine, EstimateResponse, PriceSource } from '@/types';

export function makeSource(overrides: Partial<PriceSource> = {}): PriceSource {
  return {
    id: 's1',
    source_type: 'gsa_advantage',
    name: 'GSA Advantage',
    reference: 'https://www.gsaadvantage.gov/item/123',
    unit_price: 100,
    as_of_date: '2026-09-30',
    note: null,
    found_by: 'user',
    ...overrides,
  };
}

export function makeLine(overrides: Partial<EstimateLine> = {}): EstimateLine {
  return {
    id: 'l1',
    description: 'Rack server',
    part_number: 'RS-900',
    manufacturer: null,
    quantity: 2,
    sources: [],
    manual_unit_price: null,
    manual_note: null,
    research_status: 'idle',
    research_started_at: null,
    research_run_id: null,
    research_note: null,
    research_search_suggestions: null,
    suggested_unit_price: null,
    selected_unit_price: null,
    price_basis: null,
    extended_price: null,
    priced: false,
    sources_disagree: false,
    quote_item_index: null,
    quote_unit_price: null,
    quote_price_offer: null,
    ...overrides,
  };
}

/** A line priced from one source at $100 each. */
export function makePricedLine(overrides: Partial<EstimateLine> = {}): EstimateLine {
  return makeLine({
    sources: [makeSource()],
    suggested_unit_price: 100,
    selected_unit_price: 100,
    price_basis: 'median',
    extended_price: 200,
    priced: true,
    ...overrides,
  });
}

export function makeEstimate(overrides: Partial<EstimateResponse> = {}): EstimateResponse {
  const lines = overrides.lines ?? [makeLine()];
  return {
    intake_id: 'PR-1',
    lines,
    seeded_from_quote_id: null,
    created_at: '2026-10-01T00:00:00+00:00',
    updated_at: '2026-10-01T00:00:00+00:00',
    revision: 1,
    base_year_total: lines.reduce((sum, l) => sum + (l.extended_price ?? 0), 0),
    // As on the backend: not ready while any line is still being researched.
    ready: lines.length > 0 && lines.every((l) => l.priced && l.research_status !== 'running'),
    ...overrides,
  };
}
