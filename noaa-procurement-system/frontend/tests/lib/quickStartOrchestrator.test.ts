import { afterEach, describe, expect, it, vi } from 'vitest';
import { classifySeverity, quickStartOrchestrator, waitForResearch } from '@/lib/quickStartOrchestrator';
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
    // "Servers" has no service word, so the backend's own suggestion is supply.
    vi.spyOn(intakeApi, 'create').mockResolvedValue({ id: 'PR-1', data: { requirement_kind: 'supply' } } as never);
    vi.spyOn(intakeApi, 'update').mockResolvedValue({ id: 'PR-1' } as never);
    vi.spyOn(quotesApi, 'upload').mockResolvedValue({ id: 'q1' } as never);
    vi.spyOn(quotesApi, 'analyze').mockResolvedValue(ok);
    vi.spyOn(estimatesApi, 'seed').mockResolvedValue(seeded);
  }

  const input = (onProgress: (step: string) => void) => ({
    pr: 'PR-1', ird: '', title: 'Servers', file: new File(['x'], 'q.pdf'), onProgress,
  });

  it('returns as soon as the estimate is seeded and says research is running', async () => {
    stubUpToSeed(makeEstimate({ lines: [makeLine({ research_status: 'running' })] }));
    const get = vi.spyOn(estimatesApi, 'get');
    const steps: string[] = [];

    const result = await quickStartOrchestrator(input((s) => steps.push(s)));

    expect(result.researching).toBe(true);
    // Waiting for research is the page's job, after it has saved the intake.
    expect(steps).toEqual(['create', 'upload', 'analyze']);
    expect(get).not.toHaveBeenCalled();
  });

  it('says no research is running when the seed started none', async () => {
    stubUpToSeed(makeEstimate());

    const result = await quickStartOrchestrator(input(() => {}));

    expect(result.researching).toBe(false);
  });

  it('creates the intake without a kind so the backend suggests one', async () => {
    stubUpToSeed(makeEstimate({ lines: [makePricedLine()] }));
    await quickStartOrchestrator(input(() => {}));
    expect(intakeApi.create).toHaveBeenCalledWith({ requisition_number: 'PR-1', procurement_name: 'Servers', contract_type: 'FFP' });
  });

  it('applies the quote\'s classification to the intake after analysis', async () => {
    stubUpToSeed(makeEstimate({ lines: [makePricedLine()] }));
    vi.spyOn(quotesApi, 'analyze').mockResolvedValue({
      ...ok, extracted_data: { ...fullExtraction, requirement_kind: 'service', requirement_kind_reason: 'Annual subscription.' },
    });
    await quickStartOrchestrator(input(() => {}));
    expect(intakeApi.update).toHaveBeenCalledWith('PR-1', { requirement_kind: 'service', requirement_kind_reason: 'Annual subscription.' });
  });

  it('says the quote suggested the kind when the extraction gives no reason', async () => {
    stubUpToSeed(makeEstimate({ lines: [makePricedLine()] }));
    vi.spyOn(quotesApi, 'analyze').mockResolvedValue({
      ...ok, extracted_data: { ...fullExtraction, requirement_kind: 'supply', requirement_kind_reason: null },
    });
    const result = await quickStartOrchestrator(input(() => {}));
    expect(intakeApi.update).toHaveBeenCalledWith('PR-1', { requirement_kind: 'supply', requirement_kind_reason: 'Suggested from the quote.' });
    expect(result.requirementKind).toBe('supply');
  });

  it('suggests a service from the quote\'s period when the extraction names no kind', async () => {
    stubUpToSeed(makeEstimate({ lines: [makePricedLine()] }));
    const result = await quickStartOrchestrator(input(() => {}));
    expect(intakeApi.update).toHaveBeenCalledWith('PR-1', {
      requirement_kind: 'service',
      requirement_kind_reason: 'The quote gives a service period 2026-06-01 to 2027-05-31.',
    });
    expect(result.requirementKind).toBe('service');
  });

  it('suggests a service from a service word in a line item', async () => {
    stubUpToSeed(makeEstimate({ lines: [makePricedLine()] }));
    vi.spyOn(quotesApi, 'analyze').mockResolvedValue({
      ...ok,
      extracted_data: {
        ...fullExtraction, period_end: null,
        line_items: [{ description: 'Annual maintenance', quantity: 1, unit_price: 1000, total: 1000 }],
      },
    });
    await quickStartOrchestrator(input(() => {}));
    expect(intakeApi.update).toHaveBeenCalledWith('PR-1', {
      requirement_kind: 'service', requirement_kind_reason: "Found 'maintenance' in the quote.",
    });
  });

  it('ignores a kind the extraction made up', async () => {
    stubUpToSeed(makeEstimate({ lines: [makePricedLine()] }));
    vi.spyOn(quotesApi, 'analyze').mockResolvedValue({
      ...ok,
      extracted_data: { ...fullExtraction, period_start: null, period_end: null, requirement_kind: 'IT' as never },
    });
    const result = await quickStartOrchestrator(input(() => {}));
    expect(intakeApi.update).toHaveBeenCalledWith('PR-1', {
      requirement_kind: 'supply', requirement_kind_reason: 'No service period or service terms found.',
    });
    expect(result.requirementKind).toBe('supply');
  });

  it('leaves the backend suggestion alone when the quote could not be read', async () => {
    stubUpToSeed(makeEstimate({ lines: [makePricedLine()] }));
    vi.spyOn(quotesApi, 'analyze').mockResolvedValue({ ...ok, extracted_data: null });
    const result = await quickStartOrchestrator(input(() => {}));
    expect(intakeApi.update).not.toHaveBeenCalled();
    expect(result.requirementKind).toBe('supply');
  });

  it('saves the kind before it seeds the estimate', async () => {
    stubUpToSeed(makeEstimate({ lines: [makePricedLine()] }));
    await quickStartOrchestrator(input(() => {}));
    const [updated] = vi.mocked(intakeApi.update).mock.invocationCallOrder;
    const [seeded] = vi.mocked(estimatesApi.seed).mock.invocationCallOrder;
    expect(updated).toBeLessThan(seeded);
  });

  it('carries on with the backend suggestion when the kind cannot be saved', async () => {
    stubUpToSeed(makeEstimate({ lines: [makePricedLine()] }));
    const failure = new Error('bad gateway');
    vi.spyOn(intakeApi, 'update').mockRejectedValue(failure);
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});

    const result = await quickStartOrchestrator(input(() => {}));

    expect(estimatesApi.seed).toHaveBeenCalledWith('PR-1', { quote_id: 'q1', replace: true });
    // The quote says service; what is stored is still the backend's supply.
    expect(result.requirementKind).toBe('supply');
    expect(warn).toHaveBeenCalledWith(expect.any(String), failure);
  });
});

describe('waitForResearch', () => {
  afterEach(() => vi.restoreAllMocks());

  const running = () => makeEstimate({ lines: [makeLine({ research_status: 'running' })] });
  const finished = () => makeEstimate({ lines: [makePricedLine({ research_status: 'done' })] });
  const fast = { pollMs: 1, waitMs: 1000 };

  it('waits until no line is being researched', async () => {
    const get = vi.spyOn(estimatesApi, 'get')
      .mockResolvedValueOnce(running())
      .mockResolvedValueOnce(finished());

    await waitForResearch('PR-1', fast);

    expect(get).toHaveBeenCalledTimes(2);
  });

  it('stops waiting at the limit', async () => {
    const get = vi.spyOn(estimatesApi, 'get').mockResolvedValue(running());

    await waitForResearch('PR-1', { pollMs: 1, waitMs: 20 });

    expect(get).toHaveBeenCalled();
  });

  it('keeps waiting after a failed check', async () => {
    const get = vi.spyOn(estimatesApi, 'get')
      .mockRejectedValueOnce(new Error('bad gateway'))
      .mockResolvedValueOnce(running())
      .mockResolvedValueOnce(finished());

    await waitForResearch('PR-1', fast);

    expect(get).toHaveBeenCalledTimes(3);
  });

  it('gives up after three failed checks in a row', async () => {
    const get = vi.spyOn(estimatesApi, 'get').mockRejectedValue(new Error('network'));

    await waitForResearch('PR-1', fast);

    expect(get).toHaveBeenCalledTimes(3);
  });

  it('counts only failed checks that follow one another', async () => {
    const get = vi.spyOn(estimatesApi, 'get')
      .mockRejectedValueOnce(new Error('network'))
      .mockRejectedValueOnce(new Error('network'))
      .mockResolvedValueOnce(running())
      .mockRejectedValueOnce(new Error('network'))
      .mockRejectedValueOnce(new Error('network'))
      .mockResolvedValueOnce(finished());

    await waitForResearch('PR-1', fast);

    expect(get).toHaveBeenCalledTimes(6);
  });

  it('stops checking once it is aborted', async () => {
    const abort = new AbortController();
    const get = vi.spyOn(estimatesApi, 'get').mockImplementation(async () => {
      abort.abort();
      return running();
    });

    await waitForResearch('PR-1', { ...fast, signal: abort.signal });

    expect(get).toHaveBeenCalledTimes(1);
  });

  it('does not check at all when it was aborted before the first turn', async () => {
    const abort = new AbortController();
    abort.abort();
    const get = vi.spyOn(estimatesApi, 'get').mockResolvedValue(running());

    await waitForResearch('PR-1', { ...fast, signal: abort.signal });

    expect(get).not.toHaveBeenCalled();
  });
});
