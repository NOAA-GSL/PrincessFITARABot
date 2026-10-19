import { describe, expect, it } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { http, HttpResponse } from 'msw';
import { server } from '../mocks/server';
import { useSourcing } from '@/hooks/useSourcing';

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
