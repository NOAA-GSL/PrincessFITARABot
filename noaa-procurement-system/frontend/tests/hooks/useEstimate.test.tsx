import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { server } from '../mocks/server';
import { makeEstimate, makeLine } from '../mocks/estimate';
import { estimateKey, useEstimate, useEstimateMutations } from '@/hooks/useEstimate';
import { intakeKey } from '@/hooks/useIntake';
import { intakesKey } from '@/hooks/useIntakes';
import type { EstimateResponse } from '@/types';

const API = '*/api';

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  const cached = () => qc.getQueryData<EstimateResponse | null>(estimateKey('PR-1'));
  return { qc, wrapper, cached };
}

const newLine = { description: 'Patch cable', quantity: 1 };

afterEach(() => vi.restoreAllMocks());

describe('useEstimateMutations — response ordering', () => {
  it('keeps the cached estimate when a response with a lower revision arrives after it', async () => {
    const { qc, wrapper, cached } = setup();
    qc.setQueryData(estimateKey('PR-1'), makeEstimate({ revision: 5 }));
    // Replicas' clocks differ: the older state carries the later timestamp.
    server.use(http.post(`${API}/estimates/PR-1/lines`, () => HttpResponse.json(makeEstimate({
      lines: [], revision: 4, updated_at: '2026-10-01T00:00:09+00:00',
    }))));
    const { result } = renderHook(() => useEstimateMutations('PR-1'), { wrapper });

    await act(() => result.current.addLine.mutateAsync(newLine));

    expect(cached()?.revision).toBe(5);
    expect(cached()?.lines).toHaveLength(1);
  });

  it('replaces the cached estimate when a response has a higher revision', async () => {
    const { qc, wrapper, cached } = setup();
    qc.setQueryData(estimateKey('PR-1'), makeEstimate({
      revision: 5, updated_at: '2026-10-01T00:00:09+00:00',
    }));
    // The newer state carries the earlier timestamp.
    server.use(http.post(`${API}/estimates/PR-1/lines`, () => HttpResponse.json(makeEstimate({
      lines: [makeLine(), makeLine({ id: 'l2', description: 'Patch cable' })],
      revision: 6, updated_at: '2026-10-01T00:00:01+00:00',
    }))));
    const { result } = renderHook(() => useEstimateMutations('PR-1'), { wrapper });

    await act(() => result.current.addLine.mutateAsync(newLine));

    expect(cached()?.revision).toBe(6);
    expect(cached()?.lines).toHaveLength(2);
  });

  it('ignores a read that was in flight before a change and lands after it', async () => {
    const { qc, wrapper, cached } = setup();
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => { release = resolve; });
    let reads = 0;
    server.use(
      http.get(`${API}/estimates/PR-1`, async () => {
        reads += 1;
        // The second read is answered before the change but delivered after it.
        if (reads === 2) await held;
        return HttpResponse.json(makeEstimate({ revision: 1 }));
      }),
      http.post(`${API}/estimates/PR-1/lines`, () => HttpResponse.json(makeEstimate({
        lines: [makeLine(), makeLine({ id: 'l2', description: 'Patch cable' })], revision: 2,
      }))),
    );
    const { result } = renderHook(
      () => ({ query: useEstimate('PR-1'), mutations: useEstimateMutations('PR-1') }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.query.data?.revision).toBe(1));

    act(() => { void result.current.query.refetch(); });
    await waitFor(() => expect(reads).toBe(2));
    await act(() => result.current.mutations.addLine.mutateAsync(newLine));
    expect(cached()?.revision).toBe(2);

    release();
    await waitFor(() => expect(qc.isFetching()).toBe(0));
    // Give a late response the chance to be applied before checking.
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(cached()?.revision).toBe(2);
    expect(result.current.query.data?.lines).toHaveLength(2);
  });

  it('applies quote prices to named lines and removes one', async () => {
    const { wrapper } = setup();
    const bodies: unknown[] = [];
    let removed = '';
    server.use(
      http.post(`${API}/estimates/PR-1/quote-prices`, async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json(makeEstimate({ revision: 2 }));
      }),
      http.delete(`${API}/estimates/PR-1/lines/:lineId/quote-price`, ({ params }) => {
        removed = String(params.lineId);
        return HttpResponse.json(makeEstimate({ revision: 3 }));
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    const { result } = renderHook(() => useEstimateMutations('PR-1'), { wrapper });

    await act(() => result.current.applyQuotePrices.mutateAsync(['l1']));
    await act(() => result.current.applyQuotePrices.mutateAsync(null));
    await act(() => result.current.removeQuotePrice.mutateAsync('l1'));

    expect(bodies).toEqual([{ line_ids: ['l1'] }, { line_ids: null }]);
    expect(removed).toBe('l1');
  });

  it('replaces the cached estimate with the response when a quote price is removed', async () => {
    const { qc, wrapper, cached } = setup();
    qc.setQueryData(estimateKey('PR-1'), makeEstimate({
      revision: 5,
      lines: [makeLine({
        research_status: 'done', quote_unit_price: 50, selected_unit_price: 50, extended_price: 100,
        price_basis: 'vendor_quote', priced: true,
      })],
    }));
    server.use(http.delete(`${API}/estimates/PR-1/lines/l1/quote-price`, () => HttpResponse.json(
      makeEstimate({ revision: 6, lines: [makeLine({ research_status: 'done', quote_price_offer: 50 })] }),
    )));
    const { result } = renderHook(() => useEstimateMutations('PR-1'), { wrapper });

    await act(() => result.current.removeQuotePrice.mutateAsync('l1'));

    expect(cached()?.revision).toBe(6);
    expect(cached()?.lines[0].price_basis).toBeNull();
    expect(cached()?.lines[0].quote_price_offer).toBe(50);
  });
});

describe('useEstimate — research', () => {
  it('polls while a line is being researched and stops when it is done', async () => {
    let calls = 0;
    server.use(http.get(`${API}/estimates/PR-1`, () => {
      calls += 1;
      return HttpResponse.json(calls < 3
        ? makeEstimate({ revision: calls, lines: [makeLine({ research_status: 'running' })] })
        : makeEstimate({ revision: calls, lines: [makeLine({ research_status: 'done' })] }));
    }));
    const { wrapper } = setup();
    const { result } = renderHook(() => useEstimate('PR-1', { pollMs: 20 }), { wrapper });

    await waitFor(() => expect(result.current.data?.lines[0].research_status).toBe('done'));
    const settled = calls;
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(calls).toBe(settled);
  });

  it('does not poll when nothing is being researched', async () => {
    let calls = 0;
    server.use(http.get(`${API}/estimates/PR-1`, () => {
      calls += 1;
      return HttpResponse.json(makeEstimate());
    }));
    const { wrapper } = setup();
    const { result } = renderHook(() => useEstimate('PR-1', { pollMs: 20 }), { wrapper });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(calls).toBe(1);
  });

  it('starts polling when research is started on an estimate that was idle', async () => {
    let reads = 0;
    server.use(
      http.get(`${API}/estimates/PR-1`, () => {
        reads += 1;
        return HttpResponse.json(reads === 1
          ? makeEstimate({ revision: 1 })
          : makeEstimate({ revision: 3, lines: [makeLine({ research_status: 'done' })] }));
      }),
      http.post(`${API}/estimates/PR-1/research`, () => HttpResponse.json(makeEstimate({
        revision: 2, lines: [makeLine({ research_status: 'running' })],
      }))),
    );
    const { wrapper } = setup();
    const { result } = renderHook(
      () => ({ query: useEstimate('PR-1', { pollMs: 20 }), mutations: useEstimateMutations('PR-1') }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.query.data?.revision).toBe(1));

    await act(() => result.current.mutations.research.mutateAsync({}));

    await waitFor(() => expect(result.current.query.data?.lines[0].research_status).toBe('done'));
    expect(reads).toBe(2);
  });

  it('keeps the cached estimate when a read returns an older revision', async () => {
    const { qc, wrapper, cached } = setup();
    qc.setQueryData(estimateKey('PR-1'), makeEstimate({ revision: 5 }));
    server.use(http.get(`${API}/estimates/PR-1`, () =>
      HttpResponse.json(makeEstimate({ revision: 4, lines: [] }))));
    const { result } = renderHook(() => useEstimate('PR-1'), { wrapper });

    await act(async () => { await result.current.refetch(); });

    expect(cached()?.revision).toBe(5);
    expect(cached()?.lines).toHaveLength(1);
  });

  it('starts research and caches the returned estimate', async () => {
    const { wrapper, cached } = setup();
    let body: unknown = null;
    server.use(http.post(`${API}/estimates/PR-1/research`, async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(makeEstimate({
        revision: 2, lines: [makeLine({ research_status: 'running' })],
      }));
    }));
    const { result } = renderHook(() => useEstimateMutations('PR-1'), { wrapper });

    await act(() => result.current.research.mutateAsync({ line_ids: ['l1'], force: true }));

    expect(body).toEqual({ line_ids: ['l1'], force: true });
    expect(cached()?.lines[0].research_status).toBe('running');
  });

  it('cancels reads in flight when research is started, like every other change', async () => {
    const { qc, wrapper } = setup();
    const cancel = vi.spyOn(qc, 'cancelQueries');
    server.use(http.post(`${API}/estimates/PR-1/research`, () => HttpResponse.json(makeEstimate({
      revision: 2, lines: [makeLine({ research_status: 'running' })],
    }))));
    const { result } = renderHook(() => useEstimateMutations('PR-1'), { wrapper });

    await act(() => result.current.research.mutateAsync({}));

    expect(cancel).toHaveBeenCalledWith({ queryKey: estimateKey('PR-1') });
  });

  it('polls more slowly while reads are failing', async () => {
    let calls = 0;
    server.use(http.get(`${API}/estimates/PR-1`, () => {
      calls += 1;
      if (calls === 1) return HttpResponse.json(makeEstimate({ lines: [makeLine({ research_status: 'running' })] }));
      if (calls === 2) return new HttpResponse(null, { status: 500 });
      return HttpResponse.json(makeEstimate({ revision: 2, lines: [makeLine({ research_status: 'done' })] }));
    }));
    const { wrapper } = setup();
    const { result } = renderHook(
      () => useEstimate('PR-1', { pollMs: 20, errorPollMs: 400 }), { wrapper },
    );

    await waitFor(() => expect(result.current.isError).toBe(true));
    // Several of the usual intervals pass without another read.
    await new Promise((resolve) => setTimeout(resolve, 150));
    expect(calls).toBe(2);

    await waitFor(() => expect(result.current.data?.lines[0].research_status).toBe('done'));
    expect(calls).toBe(3);
  });

  it('does not poll after a failed read when nothing is being researched', async () => {
    let calls = 0;
    server.use(http.get(`${API}/estimates/PR-1`, () => {
      calls += 1;
      return calls === 1 ? HttpResponse.json(makeEstimate()) : new HttpResponse(null, { status: 500 });
    }));
    const { wrapper } = setup();
    const { result } = renderHook(
      () => useEstimate('PR-1', { pollMs: 20, errorPollMs: 20 }), { wrapper },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    await act(async () => { await result.current.refetch(); });
    await waitFor(() => expect(result.current.isError).toBe(true));
    await new Promise((resolve) => setTimeout(resolve, 100));

    expect(calls).toBe(2);
  });

  it('refreshes the intake when a poll finds that research has finished', async () => {
    let calls = 0;
    server.use(http.get(`${API}/estimates/PR-1`, () => {
      calls += 1;
      return HttpResponse.json(calls < 3
        ? makeEstimate({ revision: calls, lines: [makeLine({ research_status: 'running' })] })
        : makeEstimate({ revision: calls, lines: [makeLine({ research_status: 'done' })] }));
    }));
    const { qc, wrapper } = setup();
    const invalidate = vi.spyOn(qc, 'invalidateQueries');
    const { result } = renderHook(() => useEstimate('PR-1', { pollMs: 20 }), { wrapper });

    await waitFor(() => expect(result.current.data?.lines[0].research_status).toBe('done'));

    // The intake's estimated value is derived from the estimate.
    expect(invalidate).toHaveBeenCalledWith({ queryKey: intakeKey('PR-1') });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: intakesKey });
    // Once, for the read that found research finished, not for every poll.
    expect(invalidate).toHaveBeenCalledTimes(2);
  });

  it('leaves the intake alone when a read finds no research to have finished', async () => {
    server.use(http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate())));
    const { qc, wrapper } = setup();
    const invalidate = vi.spyOn(qc, 'invalidateQueries');
    const { result } = renderHook(() => useEstimate('PR-1'), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    await act(async () => { await result.current.refetch(); });

    expect(invalidate).not.toHaveBeenCalled();
  });
});
