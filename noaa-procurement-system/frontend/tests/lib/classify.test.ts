import { describe, expect, it } from 'vitest';
import { isPeriodDate, suggestRequirementKind, REQUIREMENT_KIND_LABELS, SERVICE_WORDS } from '@/lib/classify';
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
    // A period value counts only if it has a digit in it.
    ['Monitors', quote({ period_start: 'N/A', period_end: 'N/A' }), 'supply', 'No service period or service terms found.'],
    ['Monitors', quote({ period_start: 'TBD', period_end: '05/31/2027' }), 'supply', 'No service period or service terms found.'],
    ['Monitors', quote({ period_start: '06/01/2026', period_end: 'TBD' }), 'supply', 'No service period or service terms found.'],
    ['Help desk support', quote({ period_start: 'N/A', period_end: 'N/A' }), 'service', "Found 'support' in the title."],
    ['Monitors', quote({ period_start: 'June 1, 2026', period_end: 'May 31, 2027' }), 'service',
      'The quote gives a service period June 1, 2026 to May 31, 2027.'],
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

  it('falls back when the extraction\'s reason is blank, and trims a real one', () => {
    expect(suggestRequirementKind('Rack servers', quote({ requirement_kind: 'service', requirement_kind_reason: '   ' })))
      .toEqual({ kind: 'service', reason: 'Suggested from the quote.' });
    expect(suggestRequirementKind('Rack servers', quote({ requirement_kind: 'service', requirement_kind_reason: '  Annual subscription. ' })))
      .toEqual({ kind: 'service', reason: 'Annual subscription.' });
  });

  it('ignores a reason that arrives without a kind and runs the rules', () => {
    expect(suggestRequirementKind('Rack servers', quote({ requirement_kind: null, requirement_kind_reason: 'Annual subscription.' })))
      .toEqual({ kind: 'supply', reason: 'No service period or service terms found.' });
    expect(suggestRequirementKind('Hosting contract', quote({ requirement_kind: null, requirement_kind_reason: 'One-time purchase.' })))
      .toEqual({ kind: 'service', reason: "Found 'hosting' in the title." });
  });

  it('lets the extraction\'s supply win over two period dates', () => {
    expect(suggestRequirementKind('Monitors', quote({
      requirement_kind: 'supply', period_start: '06/01/2026', period_end: '05/31/2027',
    }))).toEqual({ kind: 'supply', reason: 'Suggested from the quote.' });
  });

  // The same words, in the same order, as SERVICE_WORDS in backend/app/classification.py.
  it('keeps the service word list in step with the backend', () => {
    expect(SERVICE_WORDS).toEqual([
      'license', 'licence', 'licenses', 'subscription', 'subscriptions', 'support',
      'maintenance', 'renewal', 'labor', 'labour', 'hosting', 'warranty', 'training',
      'consulting', 'services', 'saas',
    ]);
  });

  it.each(SERVICE_WORDS.map((word) => [word]))('finds the service word %s', (word) => {
    expect(suggestRequirementKind(`Annual ${word} for the lab`))
      .toEqual({ kind: 'service', reason: `Found '${word}' in the title.` });
    expect(suggestRequirementKind('Monitors', quote({ product_description: `Two years of ${word.toUpperCase()}` })))
      .toEqual({ kind: 'service', reason: `Found '${word}' in the quote.` });
  });

  it('checks the title before the quote', () => {
    expect(suggestRequirementKind('Hosting contract', quote({ product_description: 'maintenance' })).reason)
      .toBe("Found 'hosting' in the title.");
  });

  it('counts a period value only when it has a digit in it', () => {
    expect(isPeriodDate('06/01/2026')).toBe(true);
    expect(isPeriodDate('June 1, 2026')).toBe(true);
    expect(isPeriodDate('N/A')).toBe(false);
    expect(isPeriodDate('TBD')).toBe(false);
    expect(isPeriodDate('')).toBe(false);
    expect(isPeriodDate(null)).toBe(false);
    expect(isPeriodDate(undefined)).toBe(false);
  });

  it('has labels for both kinds', () => {
    expect(REQUIREMENT_KIND_LABELS).toEqual({ service: 'Service', supply: 'Supply' });
  });
});
