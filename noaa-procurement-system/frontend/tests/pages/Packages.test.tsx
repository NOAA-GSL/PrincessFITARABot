import { describe, expect, it } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../mocks/server';
import Packages from '@/pages/Packages';

const API = '*/api';

function renderWithProviders(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

const PKG_COMPLETE = {
  id: 'pkg-PR-1', intake_id: 'PR-1',
  requisition_number: 'PR-1', procurement_name: 'Done',
  status: 'completed', documents: [],
  validation_issues: [], validation_warnings: [],
  created_at: '2026-04-02T00:00:00',
  vendor_name: 'Acme', total_amount: 100,
};

const PKG_FAILED = {
  id: 'pkg-PR-2', intake_id: 'PR-2',
  requisition_number: 'PR-2', procurement_name: 'Broken',
  status: 'failed', documents: [],
  validation_issues: [], validation_warnings: [],
  created_at: '2026-04-03T00:00:00',
  vendor_name: null, total_amount: null,
};

describe('Packages page', () => {
  it('shows the empty state when there are no packages', async () => {
    server.use(http.get(`${API}/packages`, () =>
      HttpResponse.json({ packages: [], total: 0, page: 1, per_page: 20 }),
    ));
    renderWithProviders(<Packages />);
    await waitFor(() => expect(screen.getByText(/No packages generated yet/i)).toBeInTheDocument());
  });

  it('renders the table with both packages by default', async () => {
    server.use(http.get(`${API}/packages`, () =>
      HttpResponse.json({ packages: [PKG_COMPLETE, PKG_FAILED], total: 2, page: 1, per_page: 20 }),
    ));
    renderWithProviders(<Packages />);
    await waitFor(() => expect(screen.getByText('Done')).toBeInTheDocument());
    expect(screen.getByText('Broken')).toBeInTheDocument();
  });

  it('filters by status when chips are toggled', async () => {
    const user = userEvent.setup();
    server.use(http.get(`${API}/packages`, () =>
      HttpResponse.json({ packages: [PKG_COMPLETE, PKG_FAILED], total: 2, page: 1, per_page: 20 }),
    ));
    renderWithProviders(<Packages />);
    await waitFor(() => expect(screen.getByText('Done')).toBeInTheDocument());

    await user.click(screen.getByRole('button', { name: /^Failed$/ }));
    // Only the Failed package should remain visible in the table
    expect(screen.queryByText('Done')).not.toBeInTheDocument();
    expect(screen.getByText('Broken')).toBeInTheDocument();
  });
});
