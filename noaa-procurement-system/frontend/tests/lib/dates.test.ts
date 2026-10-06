import { describe, expect, it } from 'vitest';
import { strictIsoDate, toIsoDate } from '@/lib/dates';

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

describe('strictIsoDate', () => {
  it('passes through ISO YYYY-MM-DD', () => {
    expect(strictIsoDate('2026-07-01')).toBe('2026-07-01');
    expect(strictIsoDate('  2026-07-01  ')).toBe('2026-07-01');
  });

  it('converts numeric M/D/YYYY', () => {
    expect(strictIsoDate('07/01/2026')).toBe('2026-07-01');
    expect(strictIsoDate('7/1/2026')).toBe('2026-07-01');
    expect(strictIsoDate('12/31/2026')).toBe('2026-12-31');
  });

  it('returns null for empty / null / whitespace', () => {
    expect(strictIsoDate(null)).toBeNull();
    expect(strictIsoDate(undefined)).toBeNull();
    expect(strictIsoDate('')).toBeNull();
    expect(strictIsoDate('   ')).toBeNull();
  });

  it.each([
    '30 days ARO', 'by June 2026', 'August 11, 2026', 'June 2026', '2026', 'Q3 2026',
    '2026-07-01T00:00:00', '2026-7-1', '07/01/26', '07-01-2026',
  ])('returns null for %s rather than guessing', (text) => {
    expect(strictIsoDate(text)).toBeNull();
  });

  it.each([
    '2026-02-31', '2026-13-01', '2026-00-10', '2026-04-00', '2025-02-29', '0000-01-01',
    '02/31/2026', '13/01/2026', '0/10/2026',
  ])('rejects the impossible date %s', (text) => {
    expect(strictIsoDate(text)).toBeNull();
  });

  it('accepts a leap day in a leap year', () => {
    expect(strictIsoDate('2028-02-29')).toBe('2028-02-29');
    expect(strictIsoDate('2/29/2028')).toBe('2028-02-29');
  });
});
