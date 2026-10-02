import { describe, expect, it } from 'vitest';
import { isResearching, validateQuantity, validateUnitPrice } from '@/lib/estimate';
import { makeEstimate, makeLine } from '../mocks/estimate';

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
