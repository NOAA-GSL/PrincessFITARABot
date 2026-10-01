import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../../mocks/server';
import { makeEstimate, makeLine, makePricedLine, makeSource } from '../../mocks/estimate';
import { EstimateEditor } from '@/components/estimate/EstimateEditor';

const API = '*/api';

function renderEditor(props: Partial<React.ComponentProps<typeof EstimateEditor>> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <EstimateEditor intakeId="PR-1" {...props} />
    </QueryClientProvider>,
  );
}

afterEach(() => vi.restoreAllMocks());

describe('EstimateEditor', () => {
  it('shows a message when the intake has no estimate', async () => {
    server.use(http.get(`${API}/estimates/PR-1`, () => new HttpResponse(null, { status: 404 })));
    renderEditor();
    expect(await screen.findByText(/no estimate yet/i)).toBeInTheDocument();
  });

  it('shows lines, the total, and what is still missing', async () => {
    server.use(http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
      lines: [makePricedLine(), makeLine({ id: 'l2', description: 'Rail kit', part_number: null })],
    }))));
    renderEditor();

    expect(await screen.findByText('Rack server')).toBeInTheDocument();
    expect(screen.getByText('Rail kit')).toBeInTheDocument();
    expect(screen.getByTestId('estimate-total')).toHaveTextContent('$200.00');
    expect(screen.getByText('1 of 2')).toBeInTheDocument();
    expect(screen.getByText('Not priced')).toBeInTheDocument();
    expect(screen.getByText(/every line needs a cited source/i)).toBeInTheDocument();
  });

  it('says the estimate is ready when every line is priced', async () => {
    server.use(http.get(`${API}/estimates/PR-1`, () =>
      HttpResponse.json(makeEstimate({ lines: [makePricedLine()] }))));
    renderEditor();
    expect(await screen.findByText(/estimate is ready/i)).toBeInTheDocument();
    expect(screen.getByText('Median of sources')).toBeInTheDocument();
  });

  it('adds a line', async () => {
    let posted: unknown = null;
    server.use(
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({ lines: [] }))),
      http.post(`${API}/estimates/PR-1/lines`, async ({ request }) => {
        posted = await request.json();
        return HttpResponse.json(makeEstimate({ lines: [makeLine({ description: 'Patch cable', quantity: 10 })] }));
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor();
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText(/^description/i), 'Patch cable');
    await user.clear(screen.getByLabelText(/^quantity/i));
    await user.type(screen.getByLabelText(/^quantity/i), '10');
    await user.click(screen.getByRole('button', { name: /add line/i }));

    await waitFor(() => expect(posted).toEqual({ description: 'Patch cable', part_number: null, quantity: 10 }));
    expect(await screen.findByText('Patch cable')).toBeInTheDocument();
  });

  it('adds a cited source to a line', async () => {
    let posted: any = null;
    server.use(
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate())),
      http.post(`${API}/estimates/PR-1/lines/l1/sources`, async ({ request }) => {
        posted = await request.json();
        return HttpResponse.json(makeEstimate({ lines: [makePricedLine()] }));
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /show details for rack server/i }));
    await user.click(screen.getByRole('button', { name: /^add source$/i }));
    await user.type(screen.getByLabelText(/source name/i), 'GSA Advantage');
    await user.type(screen.getByLabelText(/link or reference/i), 'https://www.gsaadvantage.gov/item/123');
    await user.type(screen.getByLabelText(/^unit price/i, { selector: '#new-src-l1-price' }), '100');
    await user.click(screen.getAllByRole('button', { name: /^add source$/i }).at(-1)!);

    await waitFor(() => expect(posted).toMatchObject({
      source_type: 'gsa_advantage',
      name: 'GSA Advantage',
      reference: 'https://www.gsaadvantage.gov/item/123',
      unit_price: 100,
    }));
    expect(await screen.findByText(/estimate is ready/i)).toBeInTheDocument();
  });

  it('requires a reason before saving a price with no source', async () => {
    let patched: unknown = null;
    server.use(
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate())),
      http.patch(`${API}/estimates/PR-1/lines/l1`, async ({ request }) => {
        patched = await request.json();
        return HttpResponse.json(makeEstimate({
          lines: [makeLine({
            manual_unit_price: 15, manual_note: 'Custom part', selected_unit_price: 15,
            price_basis: 'unsourced', extended_price: 30, priced: true,
          })],
        }));
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /show details for rack server/i }));
    expect(screen.getByText(/no independent pricing found/i)).toBeInTheDocument();
    await user.type(screen.getByLabelText(/^unit price/i), '15');
    await user.click(screen.getByRole('button', { name: /save price/i }));
    expect(await screen.findByText(/a reason is required/i)).toBeInTheDocument();
    expect(patched).toBeNull();

    await user.type(screen.getByLabelText(/reason no independent pricing/i), 'Custom part');
    await user.click(screen.getByRole('button', { name: /save price/i }));
    await waitFor(() => expect(patched).toEqual({ manual_unit_price: 15, manual_note: 'Custom part' }));
    expect(await screen.findByText('No independent source')).toBeInTheDocument();
  });

  it('labels the manual price as an override when the line has sources', async () => {
    server.use(http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
      lines: [makePricedLine({ sources: [makeSource(), makeSource({ id: 's2', unit_price: 120 })] })],
    }))));
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /show details for rack server/i }));
    expect(screen.getByText(/suggested price \(median of 2 sources\)/i)).toHaveTextContent('$110.00');
    expect(screen.getByLabelText(/override unit price/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/override note/i)).toBeInTheDocument();
  });

  it('removes a source', async () => {
    let deleted = false;
    server.use(
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({ lines: [makePricedLine()] }))),
      http.delete(`${API}/estimates/PR-1/lines/l1/sources/s1`, () => {
        deleted = true;
        return HttpResponse.json(makeEstimate());
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /show details for rack server/i }));
    await user.click(screen.getByRole('button', { name: /remove source gsa advantage/i }));
    await waitFor(() => expect(deleted).toBe(true));
    expect(await screen.findByText('Not priced')).toBeInTheDocument();
  });

  it('disables "Reset from quote" when no quote is linked', async () => {
    server.use(http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate())));
    renderEditor();
    expect(await screen.findByRole('button', { name: /reset from quote/i })).toBeDisabled();
  });

  it('re-seeds from the quote after confirmation', async () => {
    let posted: unknown = null;
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    server.use(
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({ lines: [makePricedLine()] }))),
      http.post(`${API}/estimates/PR-1/seed`, async ({ request }) => {
        posted = await request.json();
        return HttpResponse.json(makeEstimate({ seeded_from_quote_id: 'q-1' }));
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor({ quoteId: 'q-1' });
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /reset from quote/i }));
    await waitFor(() => expect(posted).toEqual({ quote_id: 'q-1', replace: true }));
    expect(await screen.findByText('Not priced')).toBeInTheDocument();
  });

  it('does not re-seed when the confirmation is declined', async () => {
    let posted = false;
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    server.use(
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate())),
      http.post(`${API}/estimates/PR-1/seed`, () => { posted = true; return HttpResponse.json(makeEstimate()); }),
    );
    renderEditor({ quoteId: 'q-1' });
    await userEvent.click(await screen.findByRole('button', { name: /reset from quote/i }));
    expect(posted).toBe(false);
  });

  it('lists each line once in the lines list', async () => {
    server.use(http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
      lines: [makeLine(), makeLine({ id: 'l2', description: 'Rail kit' })],
    }))));
    renderEditor();
    const list = await screen.findByRole('list', { name: /estimate lines/i });
    expect(within(list).getAllByRole('listitem')).toHaveLength(2);
  });
});
