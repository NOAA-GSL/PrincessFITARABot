import { describe, expect, it } from 'vitest';
import {
  BASIS_LABELS, canSearchAgain, isQuotePriced, isResearching, isResearchTarget, linesPhrase,
  quoteOfferLines, researchComparison, researchDifferencePhrase, validateQuantity, validateUnitPrice,
} from '@/lib/estimate';
import type { ExtractedQuoteData } from '@/types';
import { makeEstimate, makeLine, makePricedLine, makeSource } from '../mocks/estimate';

describe('validateUnitPrice', () => {
  it('accepts prices from one cent to the cap', () => {
    expect(validateUnitPrice(0.01)).toBe(true);
    expect(validateUnitPrice(1_000_000_000)).toBe(true);
  });
  it('rejects a price under one cent, which the backend would refuse', () => {
    expect(validateUnitPrice(0.004)).toBe('Enter a price of at least $0.01');
    expect(validateUnitPrice(0)).toBe('Enter a price of at least $0.01');
    expect(validateUnitPrice(NaN)).toBe('Enter a price of at least $0.01');
  });
  it('rejects a price over the cap', () => {
    expect(validateUnitPrice(1_000_000_000.01)).toBe('Enter a price of at most $1,000,000,000');
  });
});

describe('validateQuantity', () => {
  it('accepts whole numbers from 1 to the cap', () => {
    expect(validateQuantity(1)).toBe(true);
    expect(validateQuantity(1_000_000)).toBe(true);
  });
  it('rejects fractions, zero and anything over the cap', () => {
    expect(validateQuantity(1.5)).toBe('Quantity must be a whole number of at least 1');
    expect(validateQuantity(0)).toBe('Quantity must be a whole number of at least 1');
    expect(validateQuantity(1_000_001)).toBe('Quantity must be at most 1,000,000');
  });
});

describe('isResearching', () => {
  it('is true while any line is being researched', () => {
    const estimate = makeEstimate({
      lines: [makeLine(), makeLine({ id: 'l2', research_status: 'running' })],
    });
    expect(isResearching(estimate)).toBe(true);
  });
  it('is false otherwise, and for no estimate', () => {
    expect(isResearching(makeEstimate({ lines: [makeLine({ research_status: 'done' })] }))).toBe(false);
    expect(isResearching(null)).toBe(false);
    expect(isResearching(undefined)).toBe(false);
  });
});

describe('canSearchAgain', () => {
  it('is true for a line research finished on, with or without findings', () => {
    expect(canSearchAgain(makeLine({ research_status: 'done' }))).toBe(true);
    expect(canSearchAgain(makeLine({ research_status: 'failed' }))).toBe(true);
    expect(canSearchAgain(makePricedLine({ sources: [makeSource({ found_by: 'agent' })] }))).toBe(true);
  });

  it('is true for a line priced from the quote', () => {
    expect(canSearchAgain(makeLine({
      research_status: 'done', quote_unit_price: 50, price_basis: 'vendor_quote', priced: true,
    }))).toBe(true);
  });

  it('is true for a line priced from the quote whatever research last recorded', () => {
    expect(canSearchAgain(makeLine({
      research_status: 'idle', quote_unit_price: 50, price_basis: 'vendor_quote', priced: true,
    }))).toBe(true);
  });

  it('is false while the line is being researched', () => {
    expect(canSearchAgain(makeLine({ research_status: 'running' }))).toBe(false);
    expect(canSearchAgain(makeLine({
      research_status: 'running', quote_unit_price: 50, price_basis: 'vendor_quote', priced: true,
    }))).toBe(false);
  });

  it('is false for a line the person priced', () => {
    expect(canSearchAgain(makePricedLine({ research_status: 'done' }))).toBe(false);
    expect(canSearchAgain(makeLine({
      research_status: 'done', manual_unit_price: 5, manual_note: 'why',
    }))).toBe(false);
  });

  it('is false for a line research has never run on', () => {
    expect(canSearchAgain(makeLine())).toBe(false);
  });
});

describe('isQuotePriced', () => {
  it('goes by the basis the backend computed', () => {
    expect(isQuotePriced(makeLine({ quote_unit_price: 50, price_basis: 'vendor_quote' }))).toBe(true);
    expect(isQuotePriced(makeLine())).toBe(false);
    expect(isQuotePriced(makePricedLine())).toBe(false);
  });
});

describe('isResearchTarget', () => {
  it('is true for a line with nothing priced or found, researched before or not', () => {
    expect(isResearchTarget(makeLine())).toBe(true);
    expect(isResearchTarget(makeLine({ research_status: 'done' }))).toBe(true);
    expect(isResearchTarget(makeLine({ research_status: 'failed' }))).toBe(true);
  });

  it('is false for a line with a source, a hand-entered price or the quote price', () => {
    expect(isResearchTarget(makePricedLine())).toBe(false);
    expect(isResearchTarget(makePricedLine({ sources: [makeSource({ found_by: 'agent' })] }))).toBe(false);
    expect(isResearchTarget(makeLine({ manual_unit_price: 5, manual_note: 'why' }))).toBe(false);
    expect(isResearchTarget(makeLine({
      research_status: 'done', quote_unit_price: 50, price_basis: 'vendor_quote', priced: true,
    }))).toBe(false);
  });

  it('is false while the line is being researched', () => {
    expect(isResearchTarget(makeLine({ research_status: 'running' }))).toBe(false);
  });
});

describe('quoteOfferLines', () => {
  it('lists the lines with a quote price on offer', () => {
    const estimate = makeEstimate({
      lines: [makeLine(), makeLine({ id: 'l2', quote_price_offer: 50 })],
    });
    expect(quoteOfferLines(estimate).map((l) => l.id)).toEqual(['l2']);
    expect(quoteOfferLines(null)).toEqual([]);
  });
});

describe('linesPhrase', () => {
  it('counts lines in words', () => {
    expect(linesPhrase(1)).toBe('1 line');
    expect(linesPhrase(3)).toBe('3 lines');
  });
});

it('labels the vendor quote basis', () => {
  expect(BASIS_LABELS.vendor_quote).toBe('From vendor quote');
});

describe('researchComparison', () => {
  const quote = (items: { unit_price: number; quantity?: number; total?: number }[]): ExtractedQuoteData => ({
    line_items: items.map((item, i) => ({
      description: `Item ${i}`, quantity: item.quantity ?? 1, unit_price: item.unit_price, total: item.total ?? 0,
    })),
  } as ExtractedQuoteData);

  it('sums the median research price times quantity over researched lines only', () => {
    const estimate = makeEstimate({
      lines: [
        makePricedLine({ id: 'a', suggested_unit_price: 100, quantity: 2 }),
        // An override does not change what research found.
        makePricedLine({ id: 'b', suggested_unit_price: 10.5, manual_unit_price: 50, quantity: 3 }),
        // Priced from the quote: no research behind it.
        makeLine({ id: 'c', quote_unit_price: 80, price_basis: 'vendor_quote', priced: true }),
      ],
    });
    const result = researchComparison(estimate, null);
    expect(result.researchTotal).toBe(231.5);
    expect(result.researchedCount).toBe(2);
    expect(result.lineCount).toBe(3);
    expect(result.matchedCount).toBe(0);
  });

  it('is null with no researched lines', () => {
    expect(researchComparison(makeEstimate({ lines: [makeLine()] }), null).researchTotal).toBeNull();
    expect(researchComparison(undefined, null).researchTotal).toBeNull();
  });

  it('compares with the quote price of the same lines, at the estimate quantity', () => {
    const estimate = makeEstimate({
      lines: [
        makePricedLine({ id: 'a', suggested_unit_price: 90, quantity: 2, quote_item_index: 0 }),
        // Added by hand: in the research total, not in the comparison.
        makePricedLine({ id: 'b', suggested_unit_price: 40, quantity: 1, quote_item_index: null }),
        // In the quote but not researched: in neither.
        makeLine({ id: 'c', quote_item_index: 1 }),
      ],
    });
    const result = researchComparison(estimate, quote([{ unit_price: 100, quantity: 5 }, { unit_price: 7 }]));
    expect(result.researchTotal).toBe(220);
    expect(result.matchedCount).toBe(1);
    expect(result.matchedResearch).toBe(180);
    expect(result.matchedQuote).toBe(200);
  });

  it('falls back to the item total over its quantity when the unit price is missing', () => {
    const estimate = makeEstimate({
      lines: [makePricedLine({ suggested_unit_price: 10, quantity: 1, quote_item_index: 0 })],
    });
    const result = researchComparison(estimate, quote([{ unit_price: 0, quantity: 4, total: 50 }]));
    expect(result.matchedQuote).toBe(12.5);
  });

  it('skips a quote item with no price or an index past the end', () => {
    const estimate = makeEstimate({
      lines: [
        makePricedLine({ id: 'a', quote_item_index: 0 }),
        makePricedLine({ id: 'b', quote_item_index: 9 }),
      ],
    });
    expect(researchComparison(estimate, quote([{ unit_price: 0 }])).matchedCount).toBe(0);
  });
});

describe('researchDifferencePhrase', () => {
  it('says how far research is under or over the quote', () => {
    expect(researchDifferencePhrase(914, 1000)).toBe('Research is 8.6% under the quote');
    expect(researchDifferencePhrase(1250, 1000)).toBe('Research is 25.0% over the quote');
    expect(researchDifferencePhrase(1000.2, 1000)).toBe('Research matches the quote');
  });
});
