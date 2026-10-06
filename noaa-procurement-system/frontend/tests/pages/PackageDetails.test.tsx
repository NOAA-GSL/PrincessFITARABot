import { describe, expect, it } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { MemoryRouter, Routes, Route } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../mocks/server';
import PackageDetails from '@/pages/PackageDetails';

const API = '*/api';

const INTAKE = {
  id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'Cloud',
  status: 'generated',
  data: {
    requisition_number: 'PR-1', procurement_name: 'Cloud',
    contract_type: 'FFP', requirement_kind: 'supply',
    estimated_value: '5000', is_sole_source: false,
  },
  created_at: '2026-04-01T00:00:00', updated_at: '2026-04-01T00:00:00',
};

const COMPLETED_PKG = {
  id: 'pkg-PR-1', intake_id: 'PR-1',
  requisition_number: 'PR-1', procurement_name: 'Cloud',
  status: 'completed',
  documents: [
    { name: 'IGCE', filename: 'IGCE.xlsx', file_type: 'xlsx', file_size: 2048,
      download_url: '/api/files/packages/pkg-PR-1/IGCE.xlsx', generated_at: '2026-04-02T00:00:00' },
  ],
  validation_issues: [], validation_warnings: [],
  created_at: '2026-04-02T00:00:00',
  download_url: '/api/packages/pkg-PR-1/download',
  checklist: null,
};

const FAILED_PKG = { ...COMPLETED_PKG, status: 'failed', documents: [] };

function renderAt(id: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/packages/${id}`]}>
        <Routes>
          <Route path="/packages/:id" element={<PackageDetails />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('PackageDetails page', () => {
  it('renders header, intake summary, and documents for a completed package', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json(COMPLETED_PKG)),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    await waitFor(() => expect(screen.getByText('Cloud')).toBeInTheDocument());
    expect(screen.getByText('Requisition #PR-1')).toBeInTheDocument();
    expect(screen.getByText('IGCE')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /view full intake/i })).toHaveAttribute('href', '/new/PR-1/generate');
  });

  it('shows the failed card when status is failed', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json(FAILED_PKG)),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    await waitFor(() => expect(screen.getByText(/generation failed/i)).toBeInTheDocument());
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
  });

  it('shows skeleton documents while generating', async () => {
    const generating = { ...COMPLETED_PKG, status: 'generating', documents: [] };
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json(generating)),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    await waitFor(() => expect(screen.getByText('Documents')).toBeInTheDocument());
    expect(screen.getAllByLabelText('Loading').length).toBeGreaterThan(0);
  });

  it('labels a package priced from the vendor quote', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json({ ...COMPLETED_PKG, price_basis: 'vendor_quote' })),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    expect(await screen.findByText('Priced from vendor quote')).toBeInTheDocument();
  });

  it('renders the checklist card above the documents', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json({ ...COMPLETED_PKG, checklist: [
        { key: 'igce', title: 'IGCE', source: 'generated', applies: true, status: 'generated',
          document_name: 'IGCE', download_url: '/api/files/packages/pkg-PR-1/IGCE.xlsx' },
      ] })),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    const checklist = await screen.findByRole('heading', { name: /requirements package checklist/i });
    const documents = screen.getByRole('heading', { name: 'Documents' });
    expect(checklist.compareDocumentPosition(documents) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('says so when an older package has no checklist', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json(COMPLETED_PKG)),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    expect(await screen.findByText(/checklist was not recorded for this package/i)).toBeInTheDocument();
  });

  it('shows the kind label in the intake summary', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json(COMPLETED_PKG)),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    expect(await screen.findByText('FFP / Supply')).toBeInTheDocument();
  });
});
