import { afterEach, describe, expect, it, vi } from 'vitest';
import { classifySeverity, quickStartOrchestrator } from '@/lib/quickStartOrchestrator';
import { intakeApi } from '@/api/intake';
import { quotesApi } from '@/api/quotes';
import { estimatesApi } from '@/api/estimates';
import { makeEstimate, makeLine, makePricedLine } from '../mocks/estimate';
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

describe('quickStartOrchestrator — research', () => {
  afterEach(() => vi.restoreAllMocks());

  function stubUpToSeed(seeded: ReturnType<typeof makeEstimate>) {
    vi.spyOn(intakeApi, 'create').mockResolvedValue({ id: 'PR-1' } as never);
    vi.spyOn(quotesApi, 'upload').mockResolvedValue({ id: 'q1' } as never);
    vi.spyOn(quotesApi, 'analyze').mockResolvedValue(ok);
    vi.spyOn(estimatesApi, 'seed').mockResolvedValue(seeded);
  }

  const input = (onProgress: (step: string) => void) => ({
    pr: 'PR-1', ird: '', title: 'Servers', file: new File(['x'], 'q.pdf'),
    onProgress, researchPollMs: 1, researchWaitMs: 1000,
  });

  it('waits for research to finish before returning', async () => {
    stubUpToSeed(makeEstimate({ lines: [makeLine({ research_status: 'running' })] }));
    const get = vi.spyOn(estimatesApi, 'get')
      .mockResolvedValueOnce(makeEstimate({ lines: [makeLine({ research_status: 'running' })] }))
      .mockResolvedValueOnce(makeEstimate({ lines: [makePricedLine({ research_status: 'done' })] }));
    const steps: string[] = [];

    await quickStartOrchestrator(input((s) => steps.push(s)));

    expect(steps).toEqual(['create', 'upload', 'analyze', 'research']);
    expect(get).toHaveBeenCalledTimes(2);
  });

  it('skips the research step when the seed started none', async () => {
    stubUpToSeed(makeEstimate());
    const get = vi.spyOn(estimatesApi, 'get');
    const steps: string[] = [];

    await quickStartOrchestrator(input((s) => steps.push(s)));

    expect(steps).toEqual(['create', 'upload', 'analyze']);
    expect(get).not.toHaveBeenCalled();
  });

  it('stops waiting at the limit and carries on', async () => {
    stubUpToSeed(makeEstimate({ lines: [makeLine({ research_status: 'running' })] }));
    const get = vi.spyOn(estimatesApi, 'get')
      .mockResolvedValue(makeEstimate({ lines: [makeLine({ research_status: 'running' })] }));

    const result = await quickStartOrchestrator({ ...input(() => {}), researchWaitMs: 20 });

    expect(result.intakeId).toBe('PR-1');
    expect(get).toHaveBeenCalled();
  });

  it('carries on when a progress check fails', async () => {
    stubUpToSeed(makeEstimate({ lines: [makeLine({ research_status: 'running' })] }));
    const get = vi.spyOn(estimatesApi, 'get').mockRejectedValue(new Error('network'));

    const result = await quickStartOrchestrator(input(() => {}));

    expect(result.intakeId).toBe('PR-1');
    expect(get).toHaveBeenCalledTimes(1);
  });
});
