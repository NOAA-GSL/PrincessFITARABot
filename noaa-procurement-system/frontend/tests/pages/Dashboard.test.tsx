import { describe, expect, it } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../mocks/server';
import Dashboard from '@/pages/Dashboard';

// In the jsdom/Node test environment, axios sends requests with the relative
// baseURL (/api) and MSW captures them before URL resolution. Using a wildcard
// base so handlers match regardless of scheme/host prefix.
const API = '*/api';

function renderWithProviders(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

describe('Dashboard', () => {
  it('shows empty state when there are no intakes', async () => {
    server.use(
      http.get(`${API}/intake`, () =>
        HttpResponse.json({ intakes: [], total: 0, page: 1, per_page: 20 })
      ),
      http.get(`${API}/packages`, () =>
        HttpResponse.json({ packages: [], total: 0, page: 1, per_page: 20 })
      )
    );
    renderWithProviders(<Dashboard />);
    await waitFor(() =>
      expect(screen.getByText(/No procurements yet/i)).toBeInTheDocument()
    );
  });

  it('renders an in-progress intake row', async () => {
    server.use(
      http.get(`${API}/intake`, () =>
        HttpResponse.json({
          intakes: [
            {
              id: 'PR-001',
              requisition_number: 'PR-001',
              procurement_name: 'Cloud storage',
              status: 'draft',
              data: {
                requisition_number: 'PR-001',
                procurement_name: 'Cloud storage',
                contract_type: 'FFP',
                requirement_type: 'IT',
                estimated_value: '5000',
              },
              created_at: '2026-04-01T00:00:00',
              updated_at: '2026-04-01T00:00:00',
            },
          ],
          total: 1,
          page: 1,
          per_page: 20,
        })
      ),
      http.get(`${API}/packages`, () =>
        HttpResponse.json({ packages: [], total: 0, page: 1, per_page: 20 })
      )
    );

    renderWithProviders(<Dashboard />);
    await waitFor(() =>
      expect(screen.getByText('Cloud storage')).toBeInTheDocument()
    );
    expect(screen.getByText('PR-001')).toBeInTheDocument();
  });

  it('routes a completed intake into the Completed section', async () => {
    server.use(
      http.get(`${API}/intake`, () =>
        HttpResponse.json({
          intakes: [
            {
              id: 'PR-002',
              requisition_number: 'PR-002',
              procurement_name: 'Done already',
              status: 'generated',
              data: {
                requisition_number: 'PR-002',
                procurement_name: 'Done already',
                contract_type: 'FFP',
                requirement_type: 'IT',
              },
              created_at: '2026-04-01T00:00:00',
              updated_at: '2026-04-01T00:00:00',
            },
          ],
          total: 1, page: 1, per_page: 20,
        })
      ),
      http.get(`${API}/packages`, () =>
        HttpResponse.json({
          packages: [{
            id: 'pkg-PR-002',
            intake_id: 'PR-002',
            requisition_number: 'PR-002',
            procurement_name: 'Done already',
            status: 'completed',
            documents: [],
            validation_issues: [],
            validation_warnings: [],
            created_at: '2026-04-02T00:00:00',
            vendor_name: 'Acme',
            total_amount: 4321,
          }],
          total: 1, page: 1, per_page: 20,
        })
      )
    );

    renderWithProviders(<Dashboard />);
    await waitFor(() => expect(screen.getByText('Done already')).toBeInTheDocument());
    expect(screen.getByText('Acme')).toBeInTheDocument();
    expect(screen.getByText('$4,321.00')).toBeInTheDocument();
  });
});
