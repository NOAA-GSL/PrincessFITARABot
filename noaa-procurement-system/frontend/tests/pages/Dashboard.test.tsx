import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router';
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
                requirement_kind: 'supply',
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
    expect(screen.getByText('FFP / Supply')).toBeInTheDocument();
  });

  it('shows a dash for an intake saved without a kind', async () => {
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
    expect(screen.getByText('FFP / —')).toBeInTheDocument();
  });

  it('delete button confirms and removes the row', async () => {
    const user = userEvent.setup();
    vi.spyOn(window, 'confirm').mockReturnValue(true);

    let intakeCallCount = 0;
    server.use(
      http.get(`${API}/intake`, () => {
        intakeCallCount += 1;
        if (intakeCallCount === 1) {
          return HttpResponse.json({
            intakes: [
              {
                id: 'PR-DEL',
                requisition_number: 'PR-DEL',
                procurement_name: 'To be deleted',
                status: 'draft',
                data: {
                  requisition_number: 'PR-DEL',
                  procurement_name: 'To be deleted',
                  contract_type: 'FFP',
                  requirement_kind: 'supply',
                },
                created_at: '2026-04-01T00:00:00',
                updated_at: '2026-04-01T00:00:00',
              },
            ],
            total: 1,
            page: 1,
            per_page: 20,
          });
        }
        // After delete, return empty list
        return HttpResponse.json({ intakes: [], total: 0, page: 1, per_page: 20 });
      }),
      http.get(`${API}/packages`, () =>
        HttpResponse.json({ packages: [], total: 0, page: 1, per_page: 20 })
      ),
      http.delete(`${API}/intake/PR-DEL`, () => new HttpResponse(null, { status: 204 }))
    );

    renderWithProviders(<Dashboard />);

    // Row appears
    await waitFor(() =>
      expect(screen.getByText('To be deleted')).toBeInTheDocument()
    );

    const deleteBtn = screen.getByRole('button', { name: /delete procurement/i });
    await user.click(deleteBtn);

    expect(window.confirm).toHaveBeenCalledWith(
      'Delete this in-progress procurement? This cannot be undone.'
    );

    // Row disappears after refetch
    await waitFor(() =>
      expect(screen.queryByText('To be deleted')).not.toBeInTheDocument()
    );

    vi.restoreAllMocks();
  });

  it('delete button on completed package confirms and removes the row', async () => {
    const user = userEvent.setup();
    vi.spyOn(window, 'confirm').mockReturnValue(true);

    let packagesCallCount = 0;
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
                requirement_kind: 'supply',
              },
              created_at: '2026-04-01T00:00:00',
              updated_at: '2026-04-01T00:00:00',
            },
          ],
          total: 1, page: 1, per_page: 20,
        })
      ),
      http.get(`${API}/packages`, () => {
        packagesCallCount += 1;
        if (packagesCallCount === 1) {
          return HttpResponse.json({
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
          });
        }
        // After delete, return empty list — row moves out of Completed section
        return HttpResponse.json({ packages: [], total: 0, page: 1, per_page: 20 });
      }),
      http.delete(`${API}/packages/pkg-PR-002`, () => new HttpResponse(null, { status: 200 }))
    );

    renderWithProviders(<Dashboard />);

    // Row appears in completed section — vendor "Acme" is only shown there
    await waitFor(() =>
      expect(screen.getByText('Acme')).toBeInTheDocument()
    );

    const deleteBtn = screen.getByRole('button', { name: /delete package/i });
    await user.click(deleteBtn);

    expect(window.confirm).toHaveBeenCalledWith(
      'Delete this completed package? The generated files will be removed. This cannot be undone.'
    );

    // Vendor column disappears once the completed row is gone
    await waitFor(() =>
      expect(screen.queryByText('Acme')).not.toBeInTheDocument()
    );

    vi.restoreAllMocks();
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
                requirement_kind: 'supply',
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
