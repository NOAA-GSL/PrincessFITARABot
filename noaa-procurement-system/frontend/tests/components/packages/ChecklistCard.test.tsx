import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { delay, http, HttpResponse } from 'msw';
import { MutationCache, QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../../mocks/server';
import { ChecklistCard } from '@/components/packages/ChecklistCard';
import { reportMutationError } from '@/lib/queryClient';
import { toast } from '@/lib/toast';
import type { ChecklistEntry } from '@/types';

const API = '*/api';

const entry = (over: Partial<ChecklistEntry>): ChecklistEntry => ({
  key: 'igce', title: 'IGCE', source: 'generated', applies: true, status: 'generated',
  document_name: 'IGCE', download_url: '/api/files/packages/pkg-PR-1/IGCE.xlsx', ...over,
});

const NEEDED = entry({ key: 'eo_14222', title: 'EO 14222 approval information', source: 'external', status: 'needed', document_name: null, download_url: null });
// Midday UTC, so the local date is the same in every US time zone.
const PROVIDED = entry({ key: 'other_procurement_information', title: 'Other Procurement Information', source: 'external', status: 'provided', note: 'Sent by email', provided_at: '2026-10-05T12:00:00+00:00', document_name: null, download_url: null });

const INTAKE = { id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'X', status: 'draft',
  created_at: '', updated_at: '', data: { requisition_number: 'PR-1', procurement_name: 'X', contract_type: 'FFP', requirement_kind: 'supply' } };

interface CardOptions { canTick?: boolean; onDownload?: (url: string) => void }

const card = (checklist: ChecklistEntry[] | null, { canTick = true, onDownload = () => {} }: CardOptions = {}) =>
  <ChecklistCard intakeId="PR-1" checklist={checklist} canTick={canTick} onDownload={onDownload} />;

function renderCard(checklist: ChecklistEntry[] | null, options?: CardOptions) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
    mutationCache: new MutationCache({ onError: reportMutationError }),
  });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
  return render(card(checklist, options), { wrapper });
}

const noteInput = () => screen.getByLabelText('Note for EO 14222 approval information (optional)');
const saveButton = () => screen.getByRole('button', { name: 'Save: EO 14222 approval information' });
const cancelButton = () => screen.getByRole('button', { name: 'Cancel: EO 14222 approval information' });
const markButton = () => screen.getByRole('button', { name: 'Mark provided: EO 14222 approval information' });

afterEach(() => vi.restoreAllMocks());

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
    expect(screen.getByRole('button', { name: 'Download IGCE' })).toBeInTheDocument();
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

  it('tells the person what to do about a document that was not generated', () => {
    renderCard([entry({ key: 'fitara', title: 'FITARA', status: 'missing', download_url: null })]);
    expect(screen.getByText('Not generated. Open the intake and generate the package again.')).toBeInTheDocument();
  });

  it('shows the date an item was provided', () => {
    renderCard([PROVIDED]);
    expect(screen.getByText('Provided Oct 5, 2026: Sent by email')).toBeInTheDocument();
  });

  it('wraps a long note', () => {
    renderCard([PROVIDED]);
    expect(screen.getByText(/Sent by email/)).toHaveClass('break-words');
  });

  it('downloads a generated document through the page', async () => {
    const user = userEvent.setup();
    const onDownload = vi.fn();
    renderCard([entry({})], { onDownload });
    await user.click(screen.getByRole('button', { name: 'Download IGCE' }));
    expect(onDownload).toHaveBeenCalledWith('/api/files/packages/pkg-PR-1/IGCE.xlsx');
  });

  it('names the download after the title when the document has no name', () => {
    renderCard([entry({ title: 'Independent estimate', document_name: null })]);
    expect(screen.getByRole('button', { name: 'Download Independent estimate' })).toBeInTheDocument();
  });

  it('offers no download without a URL', () => {
    renderCard([entry({ download_url: null })]);
    expect(screen.getByText('Generated')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /download/i })).not.toBeInTheDocument();
  });

  it('names the tick controls after the item', async () => {
    const user = userEvent.setup();
    renderCard([NEEDED, PROVIDED]);
    expect(markButton()).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Undo provided: Other Procurement Information' })).toBeInTheDocument();
    await user.click(markButton());
    expect(noteInput()).toBeInTheDocument();
    expect(screen.getByText('Note (optional)')).toBeInTheDocument();
    expect(saveButton()).toHaveTextContent(/^Save$/);
    expect(cancelButton()).toHaveTextContent(/^Cancel$/);
  });

  it('marks an outside item provided with a note', async () => {
    const user = userEvent.setup();
    const success = vi.spyOn(toast, 'success').mockImplementation(() => '');
    let body: unknown = null;
    server.use(http.patch(`${API}/intake/PR-1/checklist/eo_14222`, async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(INTAKE);
    }));
    renderCard([NEEDED]);
    await user.click(markButton());
    await user.type(noteInput(), 'Drive link');
    await user.click(saveButton());
    await waitFor(() => expect(body).toEqual({ provided: true, note: 'Drive link' }));
    await waitFor(() => expect(success).toHaveBeenCalledWith('Marked provided'));
  });

  it('sends a blank note as null', async () => {
    const user = userEvent.setup();
    let body: unknown = null;
    server.use(http.patch(`${API}/intake/PR-1/checklist/eo_14222`, async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(INTAKE);
    }));
    renderCard([NEEDED]);
    await user.click(markButton());
    await user.type(noteInput(), '   ');
    await user.click(saveButton());
    await waitFor(() => expect(body).toEqual({ provided: true, note: null }));
  });

  it('moves focus into the note, saves on Enter and returns focus to the row', async () => {
    const user = userEvent.setup();
    let body: unknown = null;
    server.use(http.patch(`${API}/intake/PR-1/checklist/eo_14222`, async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(INTAKE);
    }));
    renderCard([NEEDED]);
    await user.click(markButton());
    expect(noteInput()).toHaveFocus();
    await user.keyboard('Drive link{Enter}');
    await waitFor(() => expect(body).toEqual({ provided: true, note: 'Drive link' }));
    await waitFor(() => expect(markButton()).toHaveFocus());
  });

  it('returns focus to the row and clears the note on Cancel', async () => {
    const user = userEvent.setup();
    renderCard([NEEDED]);
    await user.click(markButton());
    await user.type(noteInput(), 'Drive link');
    await user.click(cancelButton());
    expect(markButton()).toHaveFocus();
    await user.click(markButton());
    expect(noteInput()).toHaveValue('');
  });

  it('disables Save and Cancel while a save is in flight', async () => {
    const user = userEvent.setup();
    server.use(http.patch(`${API}/intake/PR-1/checklist/eo_14222`, async () => {
      await delay(50);
      return HttpResponse.json(INTAKE);
    }));
    renderCard([NEEDED]);
    await user.click(markButton());
    await user.click(saveButton());
    await waitFor(() => expect(saveButton()).toBeDisabled());
    expect(cancelButton()).toBeDisabled();
    await waitFor(() => expect(markButton()).toBeInTheDocument());
  });

  it('closes the editor once the item is no longer needed', async () => {
    const user = userEvent.setup();
    const view = renderCard([NEEDED]);
    await user.click(markButton());
    expect(noteInput()).toBeInTheDocument();
    view.rerender(card([{ ...NEEDED, status: 'provided' }]));
    expect(screen.queryByLabelText(/note for/i)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Undo provided: EO 14222 approval information' })).toBeInTheDocument();
  });

  it('undoes a provided item', async () => {
    const user = userEvent.setup();
    const success = vi.spyOn(toast, 'success').mockImplementation(() => '');
    let body: unknown = null;
    server.use(http.patch(`${API}/intake/PR-1/checklist/other_procurement_information`, async ({ request }) => {
      body = await request.json();
      return HttpResponse.json(INTAKE);
    }));
    renderCard([PROVIDED]);
    await user.click(screen.getByRole('button', { name: /undo/i }));
    await waitFor(() => expect(body).toEqual({ provided: false, note: null }));
    await waitFor(() => expect(success).toHaveBeenCalledWith('Mark removed'));
  });

  it('reports a failed tick once and leaves the item needed', async () => {
    const user = userEvent.setup();
    const error = vi.spyOn(toast, 'error').mockImplementation(() => '');
    vi.spyOn(console, 'error').mockImplementation(() => {});
    server.use(http.patch(`${API}/intake/PR-1/checklist/eo_14222`, () =>
      HttpResponse.json({ detail: 'boom' }, { status: 500 })));
    renderCard([NEEDED]);
    await user.click(markButton());
    await user.type(noteInput(), 'Drive link');
    await user.click(saveButton());
    await waitFor(() => expect(error).toHaveBeenCalled());
    await waitFor(() => expect(saveButton()).toBeEnabled());
    expect(error).toHaveBeenCalledTimes(1);
    expect(screen.getByText(/^Needed/)).toBeInTheDocument();
    expect(screen.queryByText(/^Provided/)).not.toBeInTheDocument();
    // The note is kept so the person can try again.
    expect(noteInput()).toHaveValue('Drive link');
  });

  it('hides the tick controls and says why when the intake was deleted', () => {
    renderCard([NEEDED, PROVIDED], { canTick: false });
    expect(screen.getByText('The intake for this package was deleted, so items can no longer be marked.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /mark provided/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /undo/i })).not.toBeInTheDocument();
  });

  it('says nothing about the intake while items can be marked', () => {
    renderCard([NEEDED, PROVIDED]);
    expect(screen.queryByText(/intake for this package was deleted/i)).not.toBeInTheDocument();
  });

  it('says when no checklist was recorded', () => {
    renderCard(null);
    expect(screen.getByText(/checklist was not recorded for this package/i)).toBeInTheDocument();
  });
});
