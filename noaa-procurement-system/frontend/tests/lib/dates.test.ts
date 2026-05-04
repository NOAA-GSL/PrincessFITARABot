import { describe, expect, it } from 'vitest';
import { toIsoDate } from '@/lib/dates';

describe('toIsoDate', () => {
  it('passes through ISO YYYY-MM-DD', () => {
    expect(toIsoDate('2026-08-11')).toBe('2026-08-11');
  });

  it('converts MM/DD/YYYY', () => {
    expect(toIsoDate('08/11/2026')).toBe('2026-08-11');
  });

  it('converts single-digit M/D/YYYY', () => {
    expect(toIsoDate('8/1/2026')).toBe('2026-08-01');
  });

  it('converts full month names via Date.parse', () => {
    expect(toIsoDate('August 11, 2026')).toBe('2026-08-11');
  });

  it('returns null for empty / null / whitespace', () => {
    expect(toIsoDate(null)).toBeNull();
    expect(toIsoDate(undefined)).toBeNull();
    expect(toIsoDate('')).toBeNull();
    expect(toIsoDate('   ')).toBeNull();
  });

  it('returns null for unparseable strings', () => {
    expect(toIsoDate('not a date')).toBeNull();
    expect(toIsoDate('Q3 2026')).toBeNull();
  });

  it('preserves single-digit month/day padding', () => {
    expect(toIsoDate('1/2/2026')).toBe('2026-01-02');
    expect(toIsoDate('12/31/2026')).toBe('2026-12-31');
  });
});
