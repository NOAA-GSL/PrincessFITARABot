import { describe, expect, it } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { http, HttpResponse } from 'msw';
import { server } from '../mocks/server';
import { sourcingKey, useSourcing } from '@/hooks/useSourcing';
import { intakeKey, useIntake } from '@/hooks/useIntake';

function wrapper({ children }: { children: React.ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

const body = (status: string, revision: number) => ({
  intake_id: 'PR-1', revision, created_at: '', updated_at: '', warnings: [], sam_configured: true,
  entries: [{ id: 'line-a', subject: 'line', line_id: 'a', item: ['UPS', '', 'APC'],
    checks: { sam_manufacturer: { status } } }],
});

describe('useSourcing', () => {
  it('polls while a check runs and stops when it is done', async () => {
    let calls = 0;
    server.use(http.get('*/api/intake/PR-1/sourcing', () => {
      calls += 1;
      return HttpResponse.json(calls < 3 ? body('running', calls) : body('done', calls));
    }));
    const { result } = renderHook(() => useSourcing('PR-1', { pollMs: 10 }), { wrapper });
    await waitFor(() => expect(result.current.data?.entries[0].checks.sam_manufacturer?.status).toBe('done'));
    const settled = calls;
    await new Promise((r) => setTimeout(r, 50));
    expect(calls).toBe(settled);
  });
});

describe('useSourcing revision guard', () => {
  const seeded = (createdAt: string, revision: number) => ({
    ...body('done', revision), created_at: createdAt,
  });

  async function readWithCache(cachedCreated: string, fetchedCreated: string) {
    server.use(http.get('*/api/intake/PR-1/sourcing', () =>
      HttpResponse.json(seeded(fetchedCreated, 1))));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(sourcingKey('PR-1'), seeded(cachedCreated, 5));
    const w = ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>);
    const { result } = renderHook(() => useSourcing('PR-1', { pollMs: 10 }), { wrapper: w });
    await waitFor(() => expect(result.current.isFetching).toBe(false));
    await waitFor(() => expect(result.current.data?.created_at).toBeDefined());
    return result.current.data;
  }

  it('shows the fetched data when the file was rebuilt (new created_at)', async () => {
    const data = await readWithCache('t1', 't2');
    await waitFor(() => expect(data?.revision).toBe(1));
  });

  it('keeps the cached data when an older revision of the same file arrives', async () => {
    const data = await readWithCache('t1', 't1');
    expect(data?.revision).toBe(5);
  });
});

describe('useSourcing intake signals', () => {
  const sig = (extra: object) => ({ ...body('done', 1), suggestion_pending: false, intake_updated_at: null, ...extra });

  it('keeps polling while a suggestion is pending', async () => {
    let calls = 0;
    server.use(http.get('*/api/intake/PR-1/sourcing', () => {
      calls += 1;
      return HttpResponse.json(sig({ suggestion_pending: calls < 3 }));
    }));
    const { result } = renderHook(() => useSourcing('PR-1', { pollMs: 10 }), { wrapper });
    await waitFor(() => expect(calls).toBeGreaterThanOrEqual(3));
    await waitFor(() => expect(result.current.data?.suggestion_pending).toBe(false));
    const settled = calls;
    await new Promise((r) => setTimeout(r, 50));
    expect(calls).toBe(settled);
  });

  it('reloads the intake when it changed on the server, and settles', async () => {
    let intakeCalls = 0;
    let sourcingCalls = 0;
    server.use(
      http.get('*/api/intake/PR-1/sourcing', () => {
        sourcingCalls += 1;
        return HttpResponse.json(sig({ intake_updated_at: 'T2' }));
      }),
      http.get('*/api/intake/PR-1', () => {
        intakeCalls += 1;
        return HttpResponse.json({ id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'x', status: 'draft',
          created_at: '', updated_at: intakeCalls >= 2 ? 'T2' : 'T1', data: {} });
      }),
    );
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const w = ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>);
    renderHook(() => { useIntake('PR-1'); return useSourcing('PR-1', { pollMs: 10 }); }, { wrapper: w });
    await waitFor(() => expect(qc.getQueryData<{ updated_at: string }>(intakeKey('PR-1'))?.updated_at).toBe('T2'));
    await new Promise((r) => setTimeout(r, 80));
    const i = intakeCalls;
    const s = sourcingCalls;
    await new Promise((r) => setTimeout(r, 80));
    expect(intakeCalls).toBe(i);
    expect(sourcingCalls).toBe(s);
    expect(intakeCalls).toBeLessThanOrEqual(2);
  });
});

describe('useSourcing stamps', () => {
  it('does not reload the intake for an older stamp', async () => {
    let intakeCalls = 0;
    server.use(
      http.get('*/api/intake/PR-1/sourcing', () => HttpResponse.json({
        ...body('done', 1), suggestion_pending: false, intake_updated_at: '2026-10-18T10:00:00+00:00' })),
      http.get('*/api/intake/PR-1', () => {
        intakeCalls += 1;
        return HttpResponse.json({ id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'x', status: 'draft',
          created_at: '', updated_at: '2026-10-18T11:00:00+00:00', data: {} });
      }),
    );
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const w = ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>);
    renderHook(() => { useIntake('PR-1'); return useSourcing('PR-1', { pollMs: 10 }); }, { wrapper: w });
    await waitFor(() => expect(qc.getQueryData(intakeKey('PR-1'))).toBeDefined());
    await new Promise((r) => setTimeout(r, 100));
    expect(intakeCalls).toBe(1);
  });

  it('keeps a newer cached intake when an older read arrives', async () => {
    server.use(http.get('*/api/intake/PR-1', () => HttpResponse.json({ id: 'PR-1', requisition_number: 'PR-1',
      procurement_name: 'x', status: 'draft', created_at: '', updated_at: '2026-10-18T10:00:00+00:00', data: {} })));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(intakeKey('PR-1'), { id: 'PR-1', updated_at: '2026-10-18T12:00:00+00:00', data: {} });
    const w = ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>);
    const { result } = renderHook(() => useIntake('PR-1'), { wrapper: w });
    await waitFor(() => expect(result.current.isFetching).toBe(false));
    await new Promise((r) => setTimeout(r, 30));
    expect(result.current.data?.updated_at).toBe('2026-10-18T12:00:00+00:00');
  });
});
