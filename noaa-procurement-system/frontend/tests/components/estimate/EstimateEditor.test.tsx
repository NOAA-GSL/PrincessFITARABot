import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../../mocks/server';
import { makeEstimate, makeLine, makePricedLine, makeSource } from '../../mocks/estimate';
import { EstimateEditor } from '@/components/estimate/EstimateEditor';
import { toast } from '@/lib/toast';

const API = '*/api';

// The client of the most recent render, for tests that wait on in-flight saves.
let qc: QueryClient;

function renderEditor(props: Partial<React.ComponentProps<typeof EstimateEditor>> = {}) {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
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

  it('totals independent research and compares it with the seeded quote on the same lines', async () => {
    server.use(
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
        seeded_from_quote_id: 'q-1',
        lines: [
          makePricedLine({ id: 'a', suggested_unit_price: 90, quantity: 2, quote_item_index: 0 }),
          makePricedLine({ id: 'b', suggested_unit_price: 40, quantity: 1, quote_item_index: null }),
          makeLine({ id: 'c', description: 'Rail kit', quote_item_index: 1 }),
        ],
      }))),
      http.get(`${API}/quotes/q-1`, () => HttpResponse.json({
        quote_id: 'q-1',
        extracted_data: { line_items: [
          { description: 'Rack server', quantity: 2, unit_price: 100, total: 200 },
          { description: 'Rail kit', quantity: 1, unit_price: 7, total: 7 },
        ] },
      })),
    );
    renderEditor({ quoteId: 'q-1' });

    expect(await screen.findByTestId('research-total')).toHaveTextContent('$220.00');
    expect(screen.getByText('Covers 2 of 3 lines')).toBeInTheDocument();
    // Only line a is in both, so the comparison is $180 against $200.
    expect(await screen.findByTestId('research-quote-total')).toHaveTextContent('$200.00');
    expect(screen.getByText('Quote, same 1 line')).toBeInTheDocument();
    expect(screen.getByText('Research is 10.0% under the quote on those lines')).toBeInTheDocument();
  });

  it('shows no research total before research has priced anything', async () => {
    server.use(http.get(`${API}/estimates/PR-1`, () =>
      HttpResponse.json(makeEstimate({ lines: [makeLine()] }))));
    renderEditor();
    expect(await screen.findByText('Rack server')).toBeInTheDocument();
    expect(screen.queryByTestId('research-total')).not.toBeInTheDocument();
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
      lines: [makePricedLine({
        sources: [makeSource(), makeSource({ id: 's2', unit_price: 120 })],
        suggested_unit_price: 110, selected_unit_price: 110, extended_price: 220,
      })],
    }))));
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /show details for rack server/i }));
    // The suggestion is the backend's figure, not a client-side recomputation.
    expect(screen.getByText(/suggested price \(median of 2 sources\)/i)).toHaveTextContent('$110.00');
    expect(screen.getByLabelText(/override unit price/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/override note/i)).toBeInTheDocument();
  });

  it('requires a note before applying an override', async () => {
    let patched: unknown = null;
    server.use(
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({ lines: [makePricedLine()] }))),
      http.patch(`${API}/estimates/PR-1/lines/l1`, async ({ request }) => {
        patched = await request.json();
        return HttpResponse.json(makeEstimate({
          lines: [makePricedLine({
            manual_unit_price: 90, manual_note: 'Excludes rack kit',
            selected_unit_price: 90, price_basis: 'override', extended_price: 180,
          })],
        }));
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /show details for rack server/i }));
    await user.type(screen.getByLabelText(/override unit price/i), '90');
    await user.click(screen.getByRole('button', { name: /apply override/i }));
    expect(await screen.findByText(/an override needs a note/i)).toBeInTheDocument();
    expect(patched).toBeNull();

    await user.type(screen.getByLabelText(/override note/i), 'Excludes rack kit');
    await user.click(screen.getByRole('button', { name: /apply override/i }));
    await waitFor(() => expect(patched).toEqual({ manual_unit_price: 90, manual_note: 'Excludes rack kit' }));
    expect(await screen.findByText('Override')).toBeInTheDocument();
  });

  it('clears an override', async () => {
    let patched: unknown = null;
    server.use(
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
        lines: [makePricedLine({
          manual_unit_price: 90, manual_note: 'Excludes rack kit',
          selected_unit_price: 90, price_basis: 'override', extended_price: 180,
        })],
      }))),
      http.patch(`${API}/estimates/PR-1/lines/l1`, async ({ request }) => {
        patched = await request.json();
        return HttpResponse.json(makeEstimate({ lines: [makePricedLine()] }));
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /show details for rack server/i }));
    await user.click(screen.getByRole('button', { name: /clear override/i }));
    await waitFor(() => expect(patched).toEqual({ manual_unit_price: null, manual_note: null }));
    expect(await screen.findByText('Median of sources')).toBeInTheDocument();
  });

  it('edits a source', async () => {
    let patched: any = null;
    server.use(
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({ lines: [makePricedLine()] }))),
      http.patch(`${API}/estimates/PR-1/lines/l1/sources/s1`, async ({ request }) => {
        patched = await request.json();
        return HttpResponse.json(makeEstimate({
          lines: [makePricedLine({
            sources: [makeSource({ unit_price: 95 })],
            suggested_unit_price: 95, selected_unit_price: 95, extended_price: 190,
          })],
        }));
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /show details for rack server/i }));
    await user.click(screen.getByRole('button', { name: /edit source gsa advantage/i }));
    const price = screen.getByLabelText(/^unit price/i, { selector: '#src-s1-price' });
    await user.clear(price);
    await user.type(price, '95');
    await user.click(screen.getByRole('button', { name: /save source/i }));

    await waitFor(() => expect(patched).toMatchObject({ name: 'GSA Advantage', unit_price: 95 }));
    expect(await screen.findByText('$95.00 each')).toBeInTheDocument();
  });

  it('edits a line and blocks a blank description', async () => {
    let patched: unknown = null;
    server.use(
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate())),
      http.patch(`${API}/estimates/PR-1/lines/l1`, async ({ request }) => {
        patched = await request.json();
        return HttpResponse.json(makeEstimate({ lines: [makeLine({ description: 'Rack server 2U', quantity: 3 })] }));
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /show details for rack server/i }));
    const description = screen.getByLabelText(/^description/i, { selector: '#desc-l1' });
    await user.clear(description);
    await user.click(screen.getByRole('button', { name: /save item/i }));
    expect(await screen.findByText(/description is required/i)).toBeInTheDocument();
    expect(patched).toBeNull();

    await user.type(description, 'Rack server 2U');
    const quantity = screen.getByLabelText(/^quantity/i, { selector: '#qty-l1' });
    await user.clear(quantity);
    await user.type(quantity, '3');
    await user.click(screen.getByRole('button', { name: /save item/i }));
    await waitFor(() => expect(patched).toEqual({
      description: 'Rack server 2U', part_number: 'RS-900', manufacturer: null, quantity: 3,
    }));
    expect(await screen.findByText('Rack server 2U')).toBeInTheDocument();
  });

  it('removes a line after confirmation', async () => {
    let deleted = false;
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    server.use(
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate())),
      http.delete(`${API}/estimates/PR-1/lines/l1`, () => {
        deleted = true;
        return HttpResponse.json(makeEstimate({ lines: [] }));
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /show details for rack server/i }));
    await user.click(screen.getByRole('button', { name: /remove line/i }));
    await waitFor(() => expect(deleted).toBe(true));
    expect(await screen.findByText(/no lines yet/i)).toBeInTheDocument();
  });

  it('offers a retry when the estimate cannot be loaded', async () => {
    let calls = 0;
    server.use(http.get(`${API}/estimates/PR-1`, () => {
      calls += 1;
      return calls === 1
        ? new HttpResponse(null, { status: 500 })
        : HttpResponse.json(makeEstimate());
    }));
    renderEditor();
    await userEvent.click(await screen.findByRole('button', { name: /retry/i }));
    expect(await screen.findByText('Rack server')).toBeInTheDocument();
  });

  it('keeps the newer estimate when responses arrive out of order', async () => {
    // The second request's response (higher revision) lands first; the first
    // request's older response must not overwrite it.
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => { release = resolve; });
    server.use(
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
        lines: [makeLine(), makeLine({ id: 'l2', description: 'Rail kit' })],
      }))),
      http.delete(`${API}/estimates/PR-1/lines/l1`, async () => {
        await held;
        return HttpResponse.json(makeEstimate({
          lines: [makeLine({ id: 'l2', description: 'Rail kit' })],
          revision: 2,
        }));
      }),
      http.post(`${API}/estimates/PR-1/lines`, () => HttpResponse.json(makeEstimate({
        lines: [makeLine({ id: 'l2', description: 'Rail kit' }), makeLine({ id: 'l3', description: 'Patch cable' })],
        revision: 3,
      }))),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /show details for rack server/i }));
    await user.click(screen.getByRole('button', { name: /remove line/i }));
    await user.type(screen.getByLabelText(/^description/i, { selector: '#new-line-description' }), 'Patch cable');
    await user.click(screen.getByRole('button', { name: /add line/i }));
    expect(await screen.findByText('Patch cable')).toBeInTheDocument();
    expect(qc.isMutating()).toBe(1); // the delete is still in flight

    release();
    await waitFor(() => expect(qc.isMutating()).toBe(0));
    // The delete's older response has now been processed and was ignored.
    expect(screen.getByText('Patch cable')).toBeInTheDocument();
    expect(screen.queryByText('Rack server')).not.toBeInTheDocument();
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

  it('caps the quantity of a new line at 1,000,000', async () => {
    let posted: any = null;
    server.use(
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({ lines: [] }))),
      http.post(`${API}/estimates/PR-1/lines`, async ({ request }) => {
        posted = await request.json();
        return HttpResponse.json(makeEstimate({ lines: [makeLine({ description: 'Screws', quantity: 1_000_000 })] }));
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor();
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText(/^description/i), 'Screws');
    const quantity = screen.getByLabelText(/^quantity/i);
    await user.clear(quantity);
    await user.type(quantity, '1000001');
    await user.click(screen.getByRole('button', { name: /add line/i }));
    expect(await screen.findByText('Quantity must be at most 1,000,000')).toBeInTheDocument();
    expect(posted).toBeNull();

    await user.clear(quantity);
    await user.type(quantity, '1000000');
    await user.click(screen.getByRole('button', { name: /add line/i }));
    await waitFor(() => expect(posted).toMatchObject({ quantity: 1_000_000 }));
  });

  it('caps a source price at $1,000,000,000', async () => {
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
    const price = screen.getByLabelText(/^unit price/i, { selector: '#new-src-l1-price' });
    await user.type(price, '1000000000.01');
    await user.click(screen.getAllByRole('button', { name: /^add source$/i }).at(-1)!);
    expect(await screen.findByText('Enter a price of at most $1,000,000,000')).toBeInTheDocument();
    expect(posted).toBeNull();

    await user.clear(price);
    await user.type(price, '1000000000');
    await user.click(screen.getAllByRole('button', { name: /^add source$/i }).at(-1)!);
    await waitFor(() => expect(posted).toMatchObject({ unit_price: 1_000_000_000 }));
  });

  it('caps a hand-entered price at $1,000,000,000', async () => {
    let patched: any = null;
    server.use(
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate())),
      http.patch(`${API}/estimates/PR-1/lines/l1`, async ({ request }) => {
        patched = await request.json();
        return HttpResponse.json(makeEstimate());
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /show details for rack server/i }));
    const price = screen.getByLabelText(/^unit price/i);
    await user.type(price, '1000000000.01');
    await user.type(screen.getByLabelText(/reason no independent pricing/i), 'Custom part');
    await user.click(screen.getByRole('button', { name: /save price/i }));
    expect(await screen.findByText('Enter a price of at most $1,000,000,000')).toBeInTheDocument();
    expect(patched).toBeNull();

    await user.clear(price);
    await user.type(price, '1000000000');
    await user.click(screen.getByRole('button', { name: /save price/i }));
    await waitFor(() => expect(patched).toEqual({ manual_unit_price: 1_000_000_000, manual_note: 'Custom part' }));
  });

  it('lists each line once in the lines list', async () => {
    server.use(http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
      lines: [makeLine(), makeLine({ id: 'l2', description: 'Rail kit' })],
    }))));
    renderEditor();
    const list = await screen.findByRole('list', { name: /estimate lines/i });
    expect(within(list).getAllByRole('listitem')).toHaveLength(2);
  });

  const agentHealth = () => http.get(`${API}/health`, () => HttpResponse.json({
    status: 'healthy', version: '1.0.0', environment: 'test', checks: { api: true },
    llm_provider: 'gemini', research_mode: 'agent',
  }));

  const shortLine = (id: string, description: string) => makeLine({
    id, description, research_status: 'done', research_note: 'No independent pricing found',
    quote_item_index: 0, quote_price_offer: 50,
  });
  const quoteLine = (id: string, description: string) => makeLine({
    id, description, research_status: 'done', quote_item_index: 0, quote_unit_price: 50,
    selected_unit_price: 50, extended_price: 100, price_basis: 'vendor_quote', priced: true,
  });

  it('applies the quote price to every line research could not price', async () => {
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    let posted: unknown = null;
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
        lines: [makePricedLine(), shortLine('l2', 'Rail kit'), shortLine('l3', 'Patch cable')],
      }))),
      http.post(`${API}/estimates/PR-1/quote-prices`, async ({ request }) => {
        posted = await request.json();
        return HttpResponse.json(makeEstimate({
          revision: 2,
          lines: [makePricedLine(), quoteLine('l2', 'Rail kit'), quoteLine('l3', 'Patch cable')],
        }));
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: 'Use quote prices for 2 lines' }));

    await waitFor(() => expect(posted).toEqual({ line_ids: null }));
    await waitFor(() => expect(toast.info).toHaveBeenCalledWith(
      '2 lines priced from the vendor quote. The IGCE will say so.',
    ));
    // Announced, since nothing else on the page says the prices changed.
    expect(await screen.findByText(/2 lines are priced from the vendor quote\. the igce will say so\./i))
      .toHaveAttribute('role', 'status');
    expect(screen.getByText(/estimate is ready/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /use quote prices for/i })).not.toBeInTheDocument();
    // The button is gone; focus is on the summary it belonged to, not lost.
    expect(screen.getByRole('group', { name: 'Estimate summary' })).toHaveFocus();
  });

  it('counts the lines the backend priced, not the offers on screen at the click', async () => {
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
        lines: [quoteLine('l1', 'Rack server'), shortLine('l2', 'Rail kit'), shortLine('l3', 'Patch cable')],
      }))),
      // One offer had gone by the time the request arrived (a source was found).
      http.post(`${API}/estimates/PR-1/quote-prices`, () => HttpResponse.json(makeEstimate({
        revision: 2,
        lines: [
          quoteLine('l1', 'Rack server'), quoteLine('l2', 'Rail kit'),
          makePricedLine({ id: 'l3', description: 'Patch cable', sources: [makeSource({ found_by: 'agent' })] }),
        ],
      }))),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: 'Use quote prices for 2 lines' }));

    await waitFor(() => expect(toast.info).toHaveBeenCalledWith(
      '1 line priced from the vendor quote. The IGCE will say so.',
    ));
    expect(toast.info).toHaveBeenCalledTimes(1);
  });

  it('holds the bulk button back while another estimate change is being saved', async () => {
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => { release = resolve; });
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
        lines: [shortLine('l1', 'Rail kit'), makeLine({ id: 'l2', description: 'Patch cable' })],
      }))),
      http.delete(`${API}/estimates/PR-1/lines/l2`, async () => {
        await held;
        return HttpResponse.json(makeEstimate({ revision: 2, lines: [shortLine('l1', 'Rail kit')] }));
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderEditor();
    const user = userEvent.setup();
    const bulk = await screen.findByRole('button', { name: 'Use quote prices for 1 line' });
    expect(bulk).toBeEnabled();

    await user.click(screen.getByRole('button', { name: /show details for patch cable/i }));
    await user.click(screen.getByRole('button', { name: /remove line/i }));

    // Nothing is being researched; the delete alone holds it back.
    await waitFor(() => expect(bulk).toBeDisabled());
    expect(qc.isMutating()).toBe(1);

    release();
    await waitFor(() => expect(qc.isMutating()).toBe(0));
    expect(screen.getByRole('button', { name: 'Use quote prices for 1 line' })).toBeEnabled();
  });

  it('says in the not-ready hint that the quote price can be used, when it is on offer', async () => {
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
        lines: [makePricedLine(), shortLine('l2', 'Rail kit')],
      }))),
    );
    renderEditor();
    expect(await screen.findByText(
      'Every line needs a cited source, or a price with a reason. Where research found nothing, you can use the quote price.',
    )).toBeInTheDocument();
  });

  it('leaves the quote price out of the not-ready hint when none is on offer', async () => {
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
        lines: [makePricedLine(), makeLine({ id: 'l2', description: 'Rail kit', research_status: 'done' })],
      }))),
    );
    renderEditor();
    expect(await screen.findByText('Every line needs a cited source, or a price with a reason.')).toBeInTheDocument();
  });

  it('words the bulk button and the note for one line', async () => {
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
        lines: [shortLine('l1', 'Rail kit'), quoteLine('l2', 'Patch cable')],
      }))),
    );
    renderEditor();
    expect(await screen.findByRole('button', { name: 'Use quote prices for 1 line' })).toBeEnabled();
    expect(screen.getByText(/1 line is priced from the vendor quote\. the igce will say so\./i)).toBeInTheDocument();
  });

  it('holds the bulk button back while a line is still being researched', async () => {
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
        lines: [shortLine('l1', 'Rail kit'), makeLine({ id: 'l2', description: 'Patch cable', research_status: 'running' })],
      }))),
    );
    renderEditor();
    expect(await screen.findByRole('button', { name: 'Use quote prices for 1 line' })).toBeDisabled();
  });

  it('shows no bulk button and no note when nothing is offered or priced from the quote', async () => {
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({ lines: [makePricedLine()] }))),
    );
    renderEditor();
    expect(await screen.findByText(/estimate is ready/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /use quote prices for/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/priced from the vendor quote/i)).not.toBeInTheDocument();
  });

  it('does not count a line priced from the quote as one to research', async () => {
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
        lines: [quoteLine('l1', 'Rail kit')],
      }))),
    );
    renderEditor();
    expect(await screen.findByRole('button', { name: /research prices/i })).toBeDisabled();
  });

  it('offers to research prices in agent mode and starts research', async () => {
    let posted: unknown = null;
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate())),
      http.post(`${API}/estimates/PR-1/research`, async ({ request }) => {
        posted = await request.json();
        return HttpResponse.json(makeEstimate({
          revision: 2, lines: [makeLine({ research_status: 'running' })],
        }));
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /research prices/i }));

    await waitFor(() => expect(posted).toEqual({}));
    expect(await screen.findByText(/researching prices for 1 line/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /research prices/i })).toBeDisabled();
  });

  it('disables "Research prices" when every line already has a price', async () => {
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () =>
        HttpResponse.json(makeEstimate({ lines: [makePricedLine()] }))),
    );
    renderEditor();
    expect(await screen.findByRole('button', { name: /research prices/i })).toBeDisabled();
  });

  it('has no research controls in manual mode', async () => {
    server.use(http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
      lines: [makeLine({ research_status: 'failed', research_note: 'Research timed out' })],
    }))));
    renderEditor();
    const user = userEvent.setup();
    await screen.findByLabelText('Estimate lines');
    // The mode arrives with the health check; wait for it before looking.
    await waitFor(() => expect(qc.isFetching()).toBe(0));
    await user.click(screen.getByRole('button', { name: /show details for rack server/i }));

    expect(screen.queryByRole('button', { name: /research prices/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /search again/i })).not.toBeInTheDocument();
    expect(screen.getByText(/price each line from independent market research/i))
      .toHaveTextContent(/a vendor quote cannot be the basis for the estimate\.$/i);
  });

  it('explains in agent mode that prices are researched automatically', async () => {
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate())),
    );
    renderEditor();
    const intro = await screen.findByText(/researched automatically/i);
    expect(intro).toHaveTextContent(
      'Where research finds no independent price for a line, you can use the quote\'s price for that line, and the IGCE will say so.',
    );
    expect(intro).not.toHaveTextContent(/cannot be the basis/i);
  });

  it('offers "Search again" on a line whose research failed, in agent mode', async () => {
    let posted: unknown = null;
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
        lines: [makeLine({ research_status: 'failed', research_note: 'Research timed out' })],
      }))),
      http.post(`${API}/estimates/PR-1/research`, async ({ request }) => {
        posted = await request.json();
        return HttpResponse.json(makeEstimate({
          revision: 2, lines: [makeLine({ research_status: 'running' })],
        }));
      }),
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json({})),
    );
    renderEditor();
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /show details for rack server/i }));
    await user.click(await screen.findByRole('button', { name: 'Search again for Rack server' }));

    await waitFor(() => expect(posted).toEqual({ line_ids: ['l1'], force: true }));
    expect(await screen.findByText('Researching...')).toBeInTheDocument();
  });

  it('disables "Research prices" while a line is being researched, even with another line waiting', async () => {
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
        lines: [
          makeLine({ research_status: 'running' }),
          makeLine({ id: 'l2', description: 'Rail kit' }),
        ],
      }))),
    );
    renderEditor();
    expect(await screen.findByRole('button', { name: /research prices/i })).toBeDisabled();
  });

  it('does not count a line priced by hand as one to research', async () => {
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
        lines: [makeLine({
          manual_unit_price: 15, manual_note: 'Custom part',
          selected_unit_price: 15, price_basis: 'unsourced', extended_price: 30, priced: true,
        })],
      }))),
    );
    renderEditor();
    expect(await screen.findByRole('button', { name: /research prices/i })).toBeDisabled();
  });

  it('says so when it cannot reach the server while prices are being researched', async () => {
    let reads = 0;
    server.use(
      agentHealth(),
      http.get(`${API}/estimates/PR-1`, () => {
        reads += 1;
        return reads === 1
          ? HttpResponse.json(makeEstimate({ lines: [makeLine({ research_status: 'running' })] }))
          : new HttpResponse(null, { status: 502 });
      }),
    );
    renderEditor();
    await screen.findByText(/researching prices for 1 line/i);
    expect(screen.queryByText("Can't reach the server. Retrying.")).not.toBeInTheDocument();

    // The next poll fails.
    await act(() => qc.refetchQueries({ queryKey: ['estimate', 'PR-1'] }));

    expect(await screen.findByText("Can't reach the server. Retrying.")).toBeInTheDocument();
    // What was loaded stays on screen.
    expect(screen.getByText('Rack server')).toBeInTheDocument();
  });

  it('holds the intro back until it knows which mode applies', async () => {
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => { release = resolve; });
    server.use(
      http.get(`${API}/health`, async () => {
        await held;
        return HttpResponse.json({
          status: 'healthy', version: '1.0.0', environment: 'test', checks: { api: true },
          llm_provider: 'gemini', research_mode: 'agent',
        });
      }),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate())),
    );
    renderEditor();
    await screen.findByLabelText('Estimate lines');

    // Neither wording yet: the manual one must not flash before the agent one.
    expect(screen.queryByText(/price each line from independent market research/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/researched automatically/i)).not.toBeInTheDocument();

    release();
    expect(await screen.findByText(/researched automatically/i)).toBeInTheDocument();
  });

  const disagreeing = (id: string) => makePricedLine({
    id, description: `Item ${id}`, sources_disagree: true,
    sources: [makeSource({ id: `${id}-a` }), makeSource({ id: `${id}-b`, name: 'CDW', unit_price: 400 })],
  });

  it('points out one line whose sources differ widely, without holding the estimate back', async () => {
    server.use(http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
      lines: [disagreeing('l1'), makePricedLine({ id: 'l2', description: 'Rail kit' })],
    }))));
    renderEditor();

    expect(await screen.findByText(
      '1 line has sources that differ widely. Check it before you generate.',
    )).toBeInTheDocument();
    // A warning, not a gate: readiness is still the backend's `ready`.
    expect(screen.getByText(/estimate is ready/i)).toBeInTheDocument();
  });

  it('counts the lines whose sources differ widely', async () => {
    server.use(http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate({
      lines: [disagreeing('l1'), disagreeing('l2'), makePricedLine({ id: 'l3', description: 'Rail kit' })],
    }))));
    renderEditor();

    expect(await screen.findByText(
      '2 lines have sources that differ widely. Check them before you generate.',
    )).toBeInTheDocument();
  });

  it('says nothing about sources differing when none do', async () => {
    server.use(http.get(`${API}/estimates/PR-1`, () =>
      HttpResponse.json(makeEstimate({ lines: [makePricedLine()] }))));
    renderEditor();

    await screen.findByText(/estimate is ready/i);
    expect(screen.queryByText(/sources that differ widely/i)).not.toBeInTheDocument();
  });
});
