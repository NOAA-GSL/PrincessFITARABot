import { describe, expect, it } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { server } from '../mocks/server';
import { makeEstimate } from '../mocks/estimate';
import { estimateKey } from '@/hooks/useEstimate';
import { useCreateIntake, useDeleteIntake } from '@/hooks/useIntake';

const API = '*/api';

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  // An estimate left in the cache by an intake that used these ids before.
  qc.setQueryData(estimateKey('PR-1'), makeEstimate({ revision: 9 }));
  qc.setQueryData(estimateKey('PR-2'), makeEstimate({ intake_id: 'PR-2', revision: 9 }));
  return { qc, wrapper };
}

// The backend starts an estimate's revision again at 1 when its intake is
// deleted or re-created, so a cached estimate must not outlive either.
describe('intake mutations — cached estimate', () => {
  it('drops the cached estimate of a deleted intake', async () => {
    const { qc, wrapper } = setup();
    server.use(http.delete(`${API}/intake/PR-1`, () => new HttpResponse(null, { status: 204 })));
    const { result } = renderHook(() => useDeleteIntake(), { wrapper });

    await act(() => result.current.mutateAsync('PR-1'));

    expect(qc.getQueryData(estimateKey('PR-1'))).toBeUndefined();
    expect(qc.getQueryData(estimateKey('PR-2'))).toBeDefined();
  });

  it('drops a cached estimate left under the id of a newly created intake', async () => {
    const { qc, wrapper } = setup();
    server.use(http.post(`${API}/intake`, () => HttpResponse.json({
      id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'X', status: 'draft',
      created_at: '2026-01-01', updated_at: '2026-01-01',
      data: { requisition_number: 'PR-1', procurement_name: 'X', contract_type: 'FFP', requirement_kind: 'supply' },
    })));
    const { result } = renderHook(() => useCreateIntake(), { wrapper });

    await act(() => result.current.mutateAsync({
      requisition_number: 'PR-1', procurement_name: 'X', contract_type: 'FFP', requirement_kind: 'supply',
    }));

    expect(qc.getQueryData(estimateKey('PR-1'))).toBeUndefined();
    expect(qc.getQueryData(estimateKey('PR-2'))).toBeDefined();
  });
});
