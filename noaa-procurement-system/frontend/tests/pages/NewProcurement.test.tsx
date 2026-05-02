import { describe, expect, it } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../mocks/server';
import NewProcurement from '@/pages/NewProcurement';

const API = '*/api';

function renderRoute(initialPath: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route path="/new" element={<NewProcurement />} />
          <Route path="/new/:intakeId" element={<NewProcurement />} />
          <Route path="/new/:intakeId/compliance" element={<NewProcurement />} />
          <Route path="/new/:intakeId/quotes" element={<NewProcurement />} />
          <Route path="/new/:intakeId/generate" element={<NewProcurement />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('NewProcurement routing', () => {
  it('renders the IntakeForm on /new', () => {
    renderRoute('/new');
    expect(screen.getByText(/Procurement basics/i)).toBeInTheDocument();
  });

  it('renders the ComplianceForm on /new/:id/compliance', async () => {
    server.use(
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({
        id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'X',
        status: 'draft', created_at: '2026-01-01', updated_at: '2026-01-01',
        data: { requisition_number: 'PR-1', procurement_name: 'X', contract_type: 'FFP', requirement_type: 'IT', current_step: 2 },
      })),
    );
    renderRoute('/new/PR-1/compliance');
    await waitFor(() => expect(screen.getByText(/Compliance flags/i)).toBeInTheDocument());
  });
});
