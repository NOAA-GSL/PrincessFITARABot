import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { delay, http, HttpResponse } from 'msw';
import { MemoryRouter, Routes, Route } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../mocks/server';
import { packagesApi } from '@/api/packages';
import { toast } from '@/lib/toast';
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

const GENERATED_ITEM = {
  key: 'igce', title: 'IGCE', source: 'generated', applies: true, status: 'generated',
  document_name: 'IGCE', download_url: '/api/files/packages/pkg-PR-1/IGCE.xlsx',
};
const NEEDED_ITEM = {
  key: 'eo_14222', title: 'EO 14222 approval information', source: 'external', applies: true, status: 'needed',
};
// Midday UTC, so the local date is the same in every US time zone.
const PROVIDED_ITEM = { ...NEEDED_ITEM, status: 'provided', note: 'Drive link', provided_at: '2026-10-05T12:00:00+00:00' };

// The client of the most recent render, for tests that look at the cache.
let qc: QueryClient;

function renderAt(id: string) {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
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

afterEach(() => vi.restoreAllMocks());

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

  it('keeps the earlier documents and says so when generating again failed', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json({ ...COMPLETED_PKG, last_attempt_failed: true })),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    expect(await screen.findByText(/generating this package again did not finish/i)).toBeInTheDocument();
    expect(screen.getByText(/from the earlier generation/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
    expect(screen.getByText('IGCE')).toBeInTheDocument();
  });

  it('keeps showing the earlier documents while the package is generated again, then the new ones', async () => {
    const success = vi.spyOn(toast, 'success').mockImplementation(() => '');
    const NEW_DOC = { ...COMPLETED_PKG.documents[0], name: 'Statement of Need', filename: 'SON.pdf', file_type: 'pdf' };
    let asked = 0;
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => {
        asked += 1;
        return HttpResponse.json(asked === 1
          // An earlier attempt had failed: while another is running that is not what there is to say.
          ? { ...COMPLETED_PKG, regenerating: true, last_attempt_failed: true }
          : { ...COMPLETED_PKG, regenerating: false, documents: [NEW_DOC] });
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    expect(await screen.findByText(/is being generated again/i)).toBeInTheDocument();
    expect(screen.getByText('IGCE')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /retry/i })).not.toBeInTheDocument();
    expect(success).not.toHaveBeenCalled();
    // It asks again by itself, though the status never left "completed".
    expect(await screen.findByText('Statement of Need', {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.queryByText(/is being generated again/i)).not.toBeInTheDocument();
    expect(success).toHaveBeenCalledTimes(1);
  }, 10000);

  it('does not call a regeneration that failed a success', async () => {
    const success = vi.spyOn(toast, 'success').mockImplementation(() => '');
    let asked = 0;
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => {
        asked += 1;
        return HttpResponse.json(asked === 1
          ? { ...COMPLETED_PKG, regenerating: true }
          : { ...COMPLETED_PKG, regenerating: false, last_attempt_failed: true });
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    expect(await screen.findByText(/is being generated again/i)).toBeInTheDocument();
    expect(await screen.findByText(/did not finish/i, {}, { timeout: 5000 })).toBeInTheDocument();
    expect(success).not.toHaveBeenCalled();
  }, 10000);

  it('says nothing about a failed attempt for a package that has none', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json({ ...COMPLETED_PKG, last_attempt_failed: false })),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    expect(await screen.findByText('IGCE')).toBeInTheDocument();
    expect(screen.queryByText(/generation failed/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /retry/i })).not.toBeInTheDocument();
  });

  it('leaves the checklist card out for a failed package', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json({ ...FAILED_PKG, checklist: [NEEDED_ITEM] })),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    expect(await screen.findByText(/generation failed/i)).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: /requirements package checklist/i })).not.toBeInTheDocument();
    expect(screen.queryByText('EO 14222 approval information')).not.toBeInTheDocument();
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

  it('labels a package partly priced from the vendor quote', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json({ ...COMPLETED_PKG, price_basis: 'partly_vendor_quote' })),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    expect(await screen.findByText('Partly priced from vendor quote')).toBeInTheDocument();
    expect(screen.queryByText('Priced from vendor quote')).not.toBeInTheDocument();
  });

  it('renders the checklist card above the documents', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json({ ...COMPLETED_PKG, checklist: [GENERATED_ITEM] })),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    const checklist = await screen.findByRole('heading', { name: /requirements package checklist/i });
    const documents = screen.getByRole('heading', { name: 'Documents' });
    expect(checklist.compareDocumentPosition(documents) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('downloads a checklist document the way the documents table does', async () => {
    const user = userEvent.setup();
    const download = vi.spyOn(packagesApi, 'downloadDocument').mockResolvedValue();
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json({ ...COMPLETED_PKG, checklist: [GENERATED_ITEM] })),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    await user.click(await screen.findByRole('button', { name: 'Download IGCE' }));
    expect(download).toHaveBeenCalledWith('/api/files/packages/pkg-PR-1/IGCE.xlsx', 'IGCE.xlsx');
  });

  it('reports a failed checklist download', async () => {
    const user = userEvent.setup();
    const error = vi.spyOn(toast, 'error').mockImplementation(() => '');
    vi.spyOn(packagesApi, 'downloadDocument').mockRejectedValue(new Error('gone'));
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json({ ...COMPLETED_PKG, checklist: [GENERATED_ITEM] })),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    await user.click(await screen.findByRole('button', { name: 'Download IGCE' }));
    await waitFor(() => expect(error).toHaveBeenCalledWith('Download failed'));
  });

  it('shows a marked item as provided once the package is read again', async () => {
    const user = userEvent.setup();
    let provided = false;
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () =>
        HttpResponse.json({ ...COMPLETED_PKG, checklist: [provided ? PROVIDED_ITEM : NEEDED_ITEM] })),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
      http.patch(`${API}/intake/PR-1/checklist/eo_14222`, () => {
        provided = true;
        return HttpResponse.json(INTAKE);
      }),
    );
    renderAt('pkg-PR-1');
    await user.click(await screen.findByRole('button', { name: /mark provided/i }));
    await user.type(screen.getByLabelText(/note for/i), 'Drive link');
    await user.click(screen.getByRole('button', { name: /^save/i }));
    expect(await screen.findByText('Provided Oct 5, 2026: Drive link')).toBeInTheDocument();
    expect(screen.queryByLabelText(/note for/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/^Needed/)).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('button', { name: /undo/i })).toHaveFocus());
  });

  it('keeps a save pending until the package has been read again', async () => {
    const user = userEvent.setup();
    let provided = false;
    let rereading = false;
    let finishReread = () => {};
    const reread = new Promise<void>((resolve) => { finishReread = resolve; });
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, async () => {
        if (provided) {
          rereading = true;
          await reread;
        }
        return HttpResponse.json({ ...COMPLETED_PKG, checklist: [provided ? PROVIDED_ITEM : NEEDED_ITEM] });
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
      http.patch(`${API}/intake/PR-1/checklist/eo_14222`, () => {
        provided = true;
        return HttpResponse.json(INTAKE);
      }),
    );
    renderAt('pkg-PR-1');
    await user.click(await screen.findByRole('button', { name: /mark provided/i }));
    await user.click(screen.getByRole('button', { name: /^save/i }));
    await waitFor(() => expect(rereading).toBe(true));
    // Long enough for a save that did not wait to have settled.
    await delay(50);
    expect(screen.getByRole('button', { name: /^save/i })).toBeDisabled();
    expect(screen.queryByRole('button', { name: /mark provided/i })).not.toBeInTheDocument();
    finishReread();
    expect(await screen.findByText(/^Provided/)).toBeInTheDocument();
  });

  it('keeps the page when the package cannot be read again after a saved tick', async () => {
    const user = userEvent.setup();
    let ticked = false;
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => ticked
        ? new HttpResponse(null, { status: 500 })
        : HttpResponse.json({ ...COMPLETED_PKG, checklist: [NEEDED_ITEM] })),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
      http.patch(`${API}/intake/PR-1/checklist/eo_14222`, () => {
        ticked = true;
        return HttpResponse.json(INTAKE);
      }),
    );
    renderAt('pkg-PR-1');
    await user.click(await screen.findByRole('button', { name: /mark provided/i }));
    await user.click(screen.getByRole('button', { name: /^save/i }));
    await waitFor(() => expect(qc.getQueryState(['package', 'pkg-PR-1'])?.status).toBe('error'));

    expect(screen.getByRole('heading', { name: /requirements package checklist/i })).toBeInTheDocument();
    expect(screen.getByText('EO 14222 approval information')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Documents' })).toBeInTheDocument();
    expect(screen.getByText('IGCE')).toBeInTheDocument();
    expect(screen.queryByText(/couldn't load package/i)).not.toBeInTheDocument();
  });

  it('shows the error card when the package cannot be loaded at all', async () => {
    server.use(http.get(`${API}/packages/pkg-PR-1`, () => new HttpResponse(null, { status: 500 })));
    renderAt('pkg-PR-1');
    expect(await screen.findByText(/couldn't load package/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /back to packages/i })).toHaveAttribute('href', '/packages');
  });

  it('stops offering ticks when the intake was deleted', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json({ ...COMPLETED_PKG, checklist: [NEEDED_ITEM, { ...PROVIDED_ITEM, key: 'other' }] })),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({ detail: 'Intake not found' }, { status: 404 })),
    );
    renderAt('pkg-PR-1');
    expect(await screen.findByText('The intake for this package was deleted, so items can no longer be marked.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /mark provided/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /undo/i })).not.toBeInTheDocument();
  });

  it('does not claim the intake was deleted when it merely could not be loaded', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json({ ...COMPLETED_PKG, checklist: [NEEDED_ITEM] })),
      http.get(`${API}/intake/PR-1`, () => new HttpResponse(null, { status: 500 })),
    );
    renderAt('pkg-PR-1');
    await waitFor(() => expect(qc.getQueryState(['intake', 'PR-1'])?.status).toBe('error'));
    expect(screen.getByRole('button', { name: /mark provided/i })).toBeInTheDocument();
    expect(screen.queryByText(/intake for this package was deleted/i)).not.toBeInTheDocument();
  });

  it('offers ticks while the intake exists', async () => {
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json({ ...COMPLETED_PKG, checklist: [NEEDED_ITEM] })),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(INTAKE)),
    );
    renderAt('pkg-PR-1');
    expect(await screen.findByText('FFP / Supply')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /mark provided/i })).toBeInTheDocument();
    expect(screen.queryByText(/intake for this package was deleted/i)).not.toBeInTheDocument();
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

  it('shows a dash for an intake saved without a kind', async () => {
    const { requirement_kind: _kind, ...data } = INTAKE.data;
    server.use(
      http.get(`${API}/packages/pkg-PR-1`, () => HttpResponse.json(COMPLETED_PKG)),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({ ...INTAKE, data })),
    );
    renderAt('pkg-PR-1');
    expect(await screen.findByText('FFP / —')).toBeInTheDocument();
  });
});
