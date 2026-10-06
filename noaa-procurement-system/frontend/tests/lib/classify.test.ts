import { describe, expect, it } from 'vitest';
import { suggestRequirementKind, REQUIREMENT_KIND_LABELS } from '@/lib/classify';
import type { ExtractedQuoteData } from '@/types';

const quote = (over: Partial<ExtractedQuoteData> = {}): ExtractedQuoteData => ({
  currency: 'USD', line_items: [], confidence_score: 0.9, ...over,
});

describe('suggestRequirementKind (mirrors backend/app/classification.py)', () => {
  it.each([
    ['Rack servers', null, 'supply', 'No service period or service terms found.'],
    ['Adobe Acrobat license renewal', null, 'service', "Found 'license' in the title."],
    ['Supportive seating', null, 'supply', 'No service period or service terms found.'],
    ['Monitors', quote({ product_description: 'Annual maintenance plan' }), 'service', "Found 'maintenance' in the quote."],
    ['Monitors', quote({ line_items: [
      { description: 'Dell U2723QE', quantity: 1, unit_price: 1, total: 1 },
      { description: '3-year Pro Support', quantity: 1, unit_price: 1, total: 1 },
    ] }), 'service', "Found 'support' in the quote."],
    ['Monitors', quote({ period_start: '06/01/2026', period_end: '05/31/2027' }), 'service',
      'The quote gives a service period 06/01/2026 to 05/31/2027.'],
    ['Monitors', quote({ period_start: '06/01/2026' }), 'supply', 'No service period or service terms found.'],
    ['SaaS platform', null, 'service', "Found 'saas' in the title."],
    ['Janitorial services', null, 'service', "Found 'services' in the title."],
    ['', null, 'supply', 'No service period or service terms found.'],
    ['Dell ProSupport Plus', null, 'supply', 'No service period or service terms found.'],
  ])('%s', (title, extracted, kind, reason) => {
    expect(suggestRequirementKind(title, extracted as ExtractedQuoteData | null)).toEqual({ kind, reason });
  });

  it('prefers the extraction\'s own classification', () => {
    expect(suggestRequirementKind('Rack servers', quote({ requirement_kind: 'service', requirement_kind_reason: 'Annual subscription.' })))
      .toEqual({ kind: 'service', reason: 'Annual subscription.' });
    expect(suggestRequirementKind('License', quote({ requirement_kind: 'supply' })))
      .toEqual({ kind: 'supply', reason: 'Suggested from the quote.' });
  });

  it('checks the title before the quote', () => {
    expect(suggestRequirementKind('Hosting contract', quote({ product_description: 'maintenance' })).reason)
      .toBe("Found 'hosting' in the title.");
  });

  it('has labels for both kinds', () => {
    expect(REQUIREMENT_KIND_LABELS).toEqual({ service: 'Service', supply: 'Supply' });
  });
});
