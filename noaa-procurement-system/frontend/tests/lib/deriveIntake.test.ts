import { describe, expect, it } from 'vitest';
import { deriveIntake } from '@/lib/deriveIntake';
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

// Defaults match defaults.json's `itia` block.
const ITIA_DEFAULTS = {
  defaultItiaNumber: 'ITIA-0-26-0001',
  itiaThresholdUsd: 150_000,
};

function callDerive(overrides: Partial<Parameters<typeof deriveIntake>[0]> = {}) {
  return deriveIntake({
    pr: 'PR-1',
    ird: '',
    title: 'X',
    extracted: fullExtraction,
    ...ITIA_DEFAULTS,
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

  it('always sets current_step to 4', () => {
    const out = callDerive();
    expect(out.current_step).toBe(4);
  });
});

describe('deriveIntake — quote-derived fields', () => {
  it('populates period and value when extraction is full', () => {
    const out = callDerive();
    expect(out.base_year_start).toBe('2026-06-01');
    expect(out.base_year_end).toBe('2027-05-31');
    expect(out.delivery_schedule).toBe('2026-06-01');
    expect(out.estimated_value).toBe('45000');
  });

  it('omits period fields when extraction lacks dates', () => {
    const out = callDerive({
      extracted: { ...fullExtraction, period_start: null, period_end: null },
    });
    expect(out.base_year_start).toBeUndefined();
    expect(out.base_year_end).toBeUndefined();
    expect(out.delivery_schedule).toBeUndefined();
  });

  it('omits estimated_value when total_amount is missing', () => {
    const out = callDerive({
      extracted: { ...fullExtraction, total_amount: null },
    });
    expect(out.estimated_value).toBeUndefined();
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

  it('does not include contract_type/requirement_type (those are POSTed at create time)', () => {
    const out = callDerive();
    expect(out.contract_type).toBeUndefined();
    expect(out.requirement_type).toBeUndefined();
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

describe('deriveIntake — ITIA auto-fill', () => {
  it('IT below threshold → default ITIA number', () => {
    const out = callDerive({ extracted: { ...fullExtraction, total_amount: 45000 } });
    expect(out.itia_number).toBe('ITIA-0-26-0001');
  });

  it('IT exactly at threshold → default ITIA number (boundary is inclusive)', () => {
    const out = callDerive({ extracted: { ...fullExtraction, total_amount: 150_000 } });
    expect(out.itia_number).toBe('ITIA-0-26-0001');
  });

  it('IT just above threshold → empty', () => {
    const out = callDerive({ extracted: { ...fullExtraction, total_amount: 150_000.01 } });
    expect(out.itia_number).toBe('');
  });

  it('IT well above threshold → empty', () => {
    const out = callDerive({ extracted: { ...fullExtraction, total_amount: 999_999 } });
    expect(out.itia_number).toBe('');
  });

  it('IT with no estimated_value → empty', () => {
    const out = callDerive({ extracted: { ...fullExtraction, total_amount: null } });
    expect(out.itia_number).toBe('');
  });

  it('itia_number is always a string across all total_amount values (NaN-path invariant)', () => {
    // estimated_value is built via String(total_amount), so NaN is unreachable from the
    // public API. This test hardens the invariant by exercising multiple parse paths.
    const amounts = [0, 1, 45_000, 149_999.99, 150_000, 150_001, 999_999, null];
    for (const total_amount of amounts) {
      const out = callDerive({ extracted: { ...fullExtraction, total_amount } });
      expect(out.itia_number).toBeDefined();
      expect(typeof out.itia_number).toBe('string');
    }
  });

  it('honors a custom threshold passed in (defaults are caller-provided)', () => {
    const out = deriveIntake({
      pr: 'PR-1', ird: '', title: 'X',
      extracted: { ...fullExtraction, total_amount: 100_000 },
      defaultItiaNumber: 'ITIA-CUSTOM-001',
      itiaThresholdUsd: 50_000,
    });
    // 100K > 50K → empty
    expect(out.itia_number).toBe('');
  });

  it('honors a custom default number when at-or-below the custom threshold', () => {
    const out = deriveIntake({
      pr: 'PR-1', ird: '', title: 'X',
      extracted: { ...fullExtraction, total_amount: 40_000 },
      defaultItiaNumber: 'ITIA-CUSTOM-001',
      itiaThresholdUsd: 50_000,
    });
    expect(out.itia_number).toBe('ITIA-CUSTOM-001');
  });
});

describe('deriveIntake — null extraction', () => {
  it('handles null extraction (no quote-derived fields)', () => {
    const out = callDerive({ extracted: null });
    expect(out.procurement_name).toBe('X');
    expect(out.current_step).toBe(4);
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
