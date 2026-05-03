import { describe, expect, it } from 'vitest';
import { formatCurrency, formatDate, formatFileSize } from '@/lib/format';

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

describe('formatFileSize', () => {
  it('returns "—" for nullish values', () => {
    expect(formatFileSize(null)).toBe('—');
    expect(formatFileSize(undefined)).toBe('—');
  });

  it('formats bytes under 1 KB', () => {
    expect(formatFileSize(0)).toBe('0 B');
    expect(formatFileSize(512)).toBe('512 B');
  });

  it('formats kilobytes', () => {
    expect(formatFileSize(1024)).toBe('1.0 KB');
    expect(formatFileSize(1536)).toBe('1.5 KB');
  });

  it('formats megabytes', () => {
    expect(formatFileSize(1024 * 1024)).toBe('1.0 MB');
    expect(formatFileSize(1024 * 1024 * 2.5)).toBe('2.5 MB');
  });

  it('formats gigabytes', () => {
    expect(formatFileSize(1024 ** 3)).toBe('1.0 GB');
  });
});
