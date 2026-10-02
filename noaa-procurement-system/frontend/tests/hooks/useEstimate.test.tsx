import { describe, expect, it } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { server } from '../mocks/server';
import { makeEstimate, makeLine } from '../mocks/estimate';
import { estimateKey, useEstimate, useEstimateMutations } from '@/hooks/useEstimate';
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
});
