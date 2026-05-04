import { describe, expect, it } from 'vitest';
import { classifySeverity } from '@/lib/quickStartOrchestrator';
import type { QuoteAnalysisResponse, ExtractedQuoteData } from '@/types';

const fullExtraction: ExtractedQuoteData = {
  vendor_name: 'Acme',
  total_amount: 1000,
  currency: 'USD',
  line_items: [],
  period_start: '2026-06-01',
  period_end: '2027-05-31',
  confidence_score: 0.9,
};

const ok: QuoteAnalysisResponse = {
  quote_id: 'q1',
  status: 'completed',
  extracted_data: fullExtraction,
};

describe('classifySeverity', () => {
  it("returns 'failed' when status is failed", () => {
    expect(classifySeverity({ ...ok, status: 'failed' })).toBe('failed');
  });

  it("returns 'sparse' when extracted_data is null", () => {
    expect(classifySeverity({ ...ok, extracted_data: null })).toBe('sparse');
  });

  it("returns 'sparse' when total_amount is missing", () => {
    expect(classifySeverity({ ...ok, extracted_data: { ...fullExtraction, total_amount: null } })).toBe('sparse');
  });

  it("returns 'sparse' when vendor_name is missing", () => {
    expect(classifySeverity({ ...ok, extracted_data: { ...fullExtraction, vendor_name: null } })).toBe('sparse');
  });

  it("returns 'sparse' when both period dates are missing", () => {
    expect(classifySeverity({ ...ok, extracted_data: { ...fullExtraction, period_start: null, period_end: null } })).toBe('sparse');
  });

  it("returns 'ok' when only one period date is present", () => {
    expect(classifySeverity({ ...ok, extracted_data: { ...fullExtraction, period_start: null } })).toBe('ok');
    expect(classifySeverity({ ...ok, extracted_data: { ...fullExtraction, period_end: null } })).toBe('ok');
  });

  it("returns 'ok' when all critical fields are present", () => {
    expect(classifySeverity(ok)).toBe('ok');
  });
});
