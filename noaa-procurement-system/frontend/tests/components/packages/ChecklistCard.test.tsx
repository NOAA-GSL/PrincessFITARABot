import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../../mocks/server';
import { ChecklistCard } from '@/components/packages/ChecklistCard';
import { toast } from '@/lib/toast';
import type { ChecklistEntry } from '@/types';

const API = '*/api';

const entry = (over: Partial<ChecklistEntry>): ChecklistEntry => ({
  key: 'igce', title: 'IGCE', source: 'generated', applies: true, status: 'generated',
  document_name: 'IGCE', download_url: '/api/files/packages/pkg-PR-1/IGCE.xlsx', ...over,
});

const NEEDED = entry({ key: 'eo_14222', title: 'EO 14222 approval information', source: 'external', status: 'needed', document_name: null, download_url: null });
const PROVIDED = entry({ key: 'other_procurement_information', title: 'Other Procurement Information', source: 'external', status: 'provided', note: 'Sent by email', provided_at: '2026-10-05T00:00:00+00:00', document_name: null, download_url: null });

const INTAKE = { id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'X', status: 'draft',
  created_at: '', updated_at: '', data: { requisition_number: 'PR-1', procurement_name: 'X', contract_type: 'FFP', requirement_kind: 'supply' } };

function renderCard(checklist: ChecklistEntry[] | null) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><ChecklistCard intakeId="PR-1" checklist={checklist} /></QueryClientProvider>);
}

describe('ChecklistCard', () => {
  it('renders every status', () => {
    renderCard([
      entry({}),
      entry({ key: 'fitara', title: 'FITARA', status: 'missing', download_url: null }),
      entry({ key: 'sole_source', title: 'Sole source justification', applies: false, status: 'not_applicable', reason: 'Not a sole-source procurement' }),
      NEEDED,
      PROVIDED,
    ]);
    expect(screen.getByRole('heading', { name: /requirements package checklist/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /download igce/i })).toHaveAttribute('href', '/api/files/packages/pkg-PR-1/IGCE.xlsx');
    expect(screen.getByText(/not generated/i)).toBeInTheDocument();
    expect(screen.getByText(/Not a sole-source procurement/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /mark provided/i })).toBeInTheDocument();
    expect(screen.getByText(/Sent by email/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /undo/i })).toBeInTheDocument();
  });

  it('gives every status visible text, not only an icon', () => {
    renderCard([
      entry({}),
      entry({ key: 'statement_of_need', title: 'Statement of Need', status: 'will_generate', download_url: null }),
      entry({ key: 'sole_source', title: 'Sole source justification', applies: false, status: 'not_applicable', reason: null }),
      NEEDED,
      PROVIDED,
    ]);
    expect(screen.getByText('Generated')).toBeInTheDocument();
    expect(screen.getByText(/not generated yet/i)).toBeInTheDocument();
    expect(screen.getByText('Not applicable')).toBeInTheDocument();
    expect(screen.getByText(/^Needed/)).toBeInTheDocument();
    expect(screen.getByText(/^Provided/)).toBeInTheDocument();
  });

  it('names the tick controls after the item', () => {
    renderCard([NEEDED, PROVIDED]);
    expect(screen.getByRole('button', { name: 'Mark provided: EO 14222 approval information' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Undo provided: Other Procurement Information' })).toBeInTheDocument();
  });

  it('marks an outside item provided with a note', async () => {
    const user = userEvent.setup();
    let body: unknown = null;
    server.use(http.patch(`${API}/intake/PR-1/checklist/eo_14222`, async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(INTAKE);
    }));
    renderCard([NEEDED]);
    await user.click(screen.getByRole('button', { name: /mark provided/i }));
    await user.type(screen.getByLabelText(/note/i), 'Drive link');
    await user.click(screen.getByRole('button', { name: /^save$/i }));
    await waitFor(() => expect(body).toEqual({ provided: true, note: 'Drive link' }));
  });

  it('undoes a provided item', async () => {
    const user = userEvent.setup();
    let body: unknown = null;
    server.use(http.patch(`${API}/intake/PR-1/checklist/other_procurement_information`, async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(INTAKE);
    }));
    renderCard([PROVIDED]);
    await user.click(screen.getByRole('button', { name: /undo/i }));
    await waitFor(() => expect(body).toEqual({ provided: false, note: null }));
  });

  it('reports a failed tick and leaves the item needed', async () => {
    const user = userEvent.setup();
    const error = vi.spyOn(toast, 'error').mockImplementation(() => '');
    server.use(http.patch(`${API}/intake/PR-1/checklist/eo_14222`, () =>
      HttpResponse.json({ detail: 'boom' }, { status: 500 })));
    renderCard([NEEDED]);
    await user.click(screen.getByRole('button', { name: /mark provided/i }));
    await user.type(screen.getByLabelText(/note/i), 'Drive link');
    await user.click(screen.getByRole('button', { name: /^save$/i }));
    await waitFor(() => expect(error).toHaveBeenCalledWith("Couldn't update the checklist"));
    expect(screen.getByText(/^Needed/)).toBeInTheDocument();
    expect(screen.queryByText(/^Provided/)).not.toBeInTheDocument();
    // The note is kept so the person can try again.
    expect(screen.getByLabelText(/note/i)).toHaveValue('Drive link');
    error.mockRestore();
  });

  it('says when no checklist was recorded', () => {
    renderCard(null);
    expect(screen.getByText(/checklist was not recorded for this package/i)).toBeInTheDocument();
  });
});
