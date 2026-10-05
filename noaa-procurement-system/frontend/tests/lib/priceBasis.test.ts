import { describe, expect, it } from 'vitest';
import {
  effectivePriceBasis,
  quoteHasPrices,
  quoteTotal,
  vendorQuoteStatement,
} from '@/lib/priceBasis';
import type { ExtractedQuoteData } from '@/types';

const quote = (overrides: Partial<ExtractedQuoteData> = {}): ExtractedQuoteData => ({
  currency: 'USD', confidence_score: 0.9, line_items: [], ...overrides,
});

describe('quoteHasPrices', () => {
  it('needs line items or a total', () => {
    expect(quoteHasPrices(null)).toBe(false);
    expect(quoteHasPrices(quote())).toBe(false);
    expect(quoteHasPrices(quote({ total_amount: 0 }))).toBe(false);
    expect(quoteHasPrices(quote({ total_amount: 12.5 }))).toBe(true);
    expect(quoteHasPrices(quote({ line_items: [{ description: 'A', quantity: 1, unit_price: 1, total: 1 }] }))).toBe(true);
    expect(quoteHasPrices(quote({ line_items: [{ description: 'A', quantity: 1, unit_price: 0, total: 0 }] }))).toBe(false);
  });
});

describe('quoteTotal', () => {
  it('prefers the stated total and sums the lines otherwise', () => {
    expect(quoteTotal(quote({ total_amount: 100, line_items: [{ description: 'A', quantity: 1, unit_price: 1, total: 1 }] }))).toBe(100);
    expect(quoteTotal(quote({ line_items: [
      { description: 'A', quantity: 1, unit_price: 1.5, total: 1.5 },
      { description: 'B', quantity: 1, unit_price: 2, total: 2 },
    ] }))).toBe(3.5);
    expect(quoteTotal(quote({ total_amount: 0, line_items: [{ description: 'A', quantity: 1, unit_price: 2, total: 2 }] }))).toBe(2);
    expect(quoteTotal(quote({ line_items: [{ description: 'A', quantity: 1, unit_price: 0, total: 0 }] }))).toBeNull();
    expect(quoteTotal(quote({ line_items: [
      { description: 'A', quantity: 1, unit_price: 0.1, total: 0.1 },
      { description: 'B', quantity: 1, unit_price: 0.2, total: 0.2 },
    ] }))).toBe(0.3);
    expect(quoteTotal(quote())).toBeNull();
    expect(quoteTotal(null)).toBeNull();
  });
});

describe('effectivePriceBasis', () => {
  it('honours the opt-out only in manual mode', () => {
    expect(effectivePriceBasis({ price_basis: 'vendor_quote' }, 'manual')).toBe('vendor_quote');
    expect(effectivePriceBasis({ price_basis: 'vendor_quote' }, 'agent')).toBe('independent_estimate');
    expect(effectivePriceBasis({ price_basis: 'independent_estimate' }, 'manual')).toBe('independent_estimate');
    expect(effectivePriceBasis({}, 'manual')).toBe('independent_estimate');
    expect(effectivePriceBasis(null, 'manual')).toBe('independent_estimate');
  });

  it('is unknown until the health check answers', () => {
    expect(effectivePriceBasis({ price_basis: 'vendor_quote' }, undefined)).toBeUndefined();
  });
});

describe('vendorQuoteStatement', () => {
  it('names what is known and leaves out the rest', () => {
    expect(vendorQuoteStatement(quote({ quote_number: 'Q-77', vendor_name: 'Acme', quote_date: '2026-09-01' })))
      .toBe('This estimate is based on vendor quote Q-77 from Acme, dated 2026-09-01. Independent market research was not performed.');
    expect(vendorQuoteStatement(quote({ vendor_name: 'Acme' })))
      .toBe('This estimate is based on vendor quote from Acme. Independent market research was not performed.');
    expect(vendorQuoteStatement(null))
      .toBe('This estimate is based on vendor quote. Independent market research was not performed.');
  });
});
