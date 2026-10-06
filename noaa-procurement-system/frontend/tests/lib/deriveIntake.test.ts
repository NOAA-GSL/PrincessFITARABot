import { describe, expect, it } from 'vitest';
import { deriveIntake, deriveItiaNumber } from '@/lib/deriveIntake';
import type { ExtractedQuoteData } from '@/types';

const fullExtraction: ExtractedQuoteData = {
  vendor_name: 'Acme',
  quote_number: 'Q-1',
  total_amount: 45000,
  currency: 'USD',
  line_items: [],
  period_start: '2026-06-01',
  period_end: '2027-05-31',
  confidence_score: 0.9,
};

function callDerive(overrides: Partial<Parameters<typeof deriveIntake>[0]> = {}) {
  return deriveIntake({
    pr: 'PR-1',
    ird: '',
    title: 'X',
    extracted: fullExtraction,
    ...overrides,
  });
}

describe('deriveIntake — direct mappings', () => {
  it('maps title to procurement_name, ict_item_name, system_name', () => {
    const out = callDerive({ title: 'Widget Subscription' });
    expect(out.procurement_name).toBe('Widget Subscription');
    expect(out.ict_item_name).toBe('Widget Subscription');
    expect(out.system_name).toBe('Widget Subscription');
  });

  it('passes through ird_number (may be empty)', () => {
    const withIrd = callDerive({ ird: 'IRD-3-26-0034' });
    expect(withIrd.ird_number).toBe('IRD-3-26-0034');

    const noIrd = callDerive({ ird: '' });
    expect(noIrd.ird_number).toBe('');
  });

  it('always sets current_step to 3 (Estimate), where the seeded lines still need pricing', () => {
    const out = callDerive();
    expect(out.current_step).toBe(3);
  });
});

describe('deriveIntake — quote-derived fields', () => {
  it('populates the period when extraction is full', () => {
    const out = callDerive();
    expect(out.base_year_start).toBe('2026-06-01');
    expect(out.base_year_end).toBe('2027-05-31');
    expect(out.delivery_schedule).toBeUndefined();
  });

  it('derives the delivery date from the period start only for a supply', () => {
    const out = callDerive({ extracted: { ...fullExtraction, requirement_kind: 'supply' } });
    expect(out.delivery_schedule).toBe('2026-06-01');
    expect(callDerive({ extracted: { ...fullExtraction, requirement_kind: 'service' } }).delivery_schedule).toBeUndefined();
  });

  it('never sets the kind itself', () => {
    expect(callDerive().requirement_kind).toBeUndefined();
  });

  it('omits period fields when extraction lacks dates', () => {
    const out = callDerive({
      extracted: { ...fullExtraction, period_start: null, period_end: null },
    });
    expect(out.base_year_start).toBeUndefined();
    expect(out.base_year_end).toBeUndefined();
    expect(out.delivery_schedule).toBeUndefined();
  });

  it('never takes the estimated value from the quote total', () => {
    const out = callDerive();
    expect(out.estimated_value).toBeUndefined();
  });

  it('leaves the ITIA number empty until the estimate has a total', () => {
    expect(callDerive().itia_number).toBe('');
  });
});

describe('deriveIntake — defaults', () => {
  it('applies CLI-parity defaults', () => {
    const out = callDerive();
    expect(out.is_renewal).toBe(false);
    expect(out.is_sole_source).toBeUndefined();
    expect(out.option_years).toBe(0);
  });

  it('does NOT default section_508_applicable (compliance call belongs to user)', () => {
    const out = callDerive();
    expect(out.section_508_applicable).toBeUndefined();
  });

  it('does not include contract_type/requirement_kind (the contract type is POSTed at create time; the kind is suggested)', () => {
    const out = callDerive();
    expect(out.contract_type).toBeUndefined();
    expect(out.requirement_kind).toBeUndefined();
  });

  it('does NOT include backend-managed fields (no clobber via PUT)', () => {
    const out = callDerive();
    expect(out.fisma_id).toBeUndefined();
    expect(out.contact_name).toBeUndefined();
    expect(out.contact_phone).toBeUndefined();
    expect(out.contact_email).toBeUndefined();
    expect(out.office).toBeUndefined();
  });
});

describe('deriveItiaNumber', () => {
  const DEFAULT = 'ITIA-0-26-0001';
  const THRESHOLD = 150_000;

  it('below threshold → default ITIA number', () => {
    expect(deriveItiaNumber(45_000, DEFAULT, THRESHOLD)).toBe(DEFAULT);
  });

  it('exactly at threshold → default ITIA number (boundary is inclusive)', () => {
    expect(deriveItiaNumber(150_000, DEFAULT, THRESHOLD)).toBe(DEFAULT);
  });

  it('just above threshold → empty', () => {
    expect(deriveItiaNumber(150_000.01, DEFAULT, THRESHOLD)).toBe('');
  });

  it('well above threshold → empty', () => {
    expect(deriveItiaNumber(999_999, DEFAULT, THRESHOLD)).toBe('');
  });

  it('no estimated value yet → empty', () => {
    expect(deriveItiaNumber(null, DEFAULT, THRESHOLD)).toBe('');
    expect(deriveItiaNumber(Number.NaN, DEFAULT, THRESHOLD)).toBe('');
  });

  it('honors a custom threshold and default number', () => {
    expect(deriveItiaNumber(100_000, 'ITIA-CUSTOM-001', 50_000)).toBe('');
    expect(deriveItiaNumber(40_000, 'ITIA-CUSTOM-001', 50_000)).toBe('ITIA-CUSTOM-001');
  });
});

describe('deriveIntake — null extraction', () => {
  it('handles null extraction (no quote-derived fields)', () => {
    const out = callDerive({ extracted: null });
    expect(out.procurement_name).toBe('X');
    expect(out.current_step).toBe(3);
    expect(out.base_year_start).toBeUndefined();
    expect(out.estimated_value).toBeUndefined();
    expect(out.itia_number).toBe('');
  });
});

describe('inferNoaalinkCategories', () => {
  it('infers Hardware + Services for a UPS buy with installation, not Software', () => {
    const out = callDerive({
      title: 'UPS Replacement',
      extracted: {
        ...fullExtraction,
        product_description: 'APC Smart-UPS battery backup with on-site installation',
      },
    });
    expect(out.noaalink_categories).toContain('Hardware');
    expect(out.noaalink_categories).toContain('Services');
    expect(out.noaalink_categories).not.toContain('Software');
  });

  it('infers Software for a subscription/license buy', () => {
    const out = callDerive({
      title: 'Oracle Linux Support Renewal',
      extracted: { ...fullExtraction, product_description: 'Annual software subscription license' },
    });
    expect(out.noaalink_categories).toContain('Software');
  });

  it('leaves categories unset when nothing matches', () => {
    const out = callDerive({
      title: 'Generic procurement',
      extracted: { ...fullExtraction, product_description: 'Generic procurement item' },
    });
    expect(out.noaalink_categories).toBeUndefined();
  });
});
