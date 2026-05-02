import { describe, expect, it } from 'vitest';
import { formatCurrency, formatDate } from '@/lib/format';

describe('formatCurrency', () => {
  it('formats whole-dollar values', () => {
    expect(formatCurrency(1234)).toBe('$1,234.00');
  });
  it('formats sub-dollar values', () => {
    expect(formatCurrency(0.5)).toBe('$0.50');
  });
  it('returns em-dash for null', () => {
    expect(formatCurrency(null)).toBe('—');
  });
  it('returns em-dash for undefined', () => {
    expect(formatCurrency(undefined)).toBe('—');
  });
});

describe('formatDate', () => {
  it('formats ISO timestamps to MMM D, YYYY', () => {
    expect(formatDate('2026-04-15T12:00:00Z')).toBe('Apr 15, 2026');
  });
  it('returns em-dash for null', () => {
    expect(formatDate(null)).toBe('—');
  });
  it('returns em-dash for empty string', () => {
    expect(formatDate('')).toBe('—');
  });
});
