import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { delay, http, HttpResponse } from 'msw';
import { MutationCache, QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../../mocks/server';
import { makeEstimate, makeLine } from '../../mocks/estimate';
import { reportMutationError } from '@/lib/queryClient';
import { EstimateSection } from '@/components/estimate/EstimateSection';
import type { IntakeData } from '@/types';

const API = '*/api';

const INTAKE: IntakeData = {
  requisition_number: 'PR-1', procurement_name: 'Widgets',
  contract_type: 'FFP', requirement_kind: 'supply', is_it_purchase: true, quote_id: 'q1',
};

const QUOTE = {
  quote_id: 'q1', status: 'completed',
  extracted_data: {
    vendor_name: 'Acme', quote_number: 'Q-77', quote_date: '2026-09-01',
    total_amount: 45000, currency: 'USD', confidence_score: 0.9, line_items: [],
  },
};

const health = (research_mode: 'agent' | 'manual') =>
  http.get(`${API}/health`, () => HttpResponse.json({
    status: 'healthy', version: '1.0.0', environment: 'test', checks: { api: true },
    llm_provider: 'gemini', research_mode,
  }));

const unpricedEstimate = http.get(`${API}/estimates/PR-1`, () =>
  HttpResponse.json(makeEstimate({ lines: [makeLine()] })));
const quoteHandler = (quote: object = QUOTE) => http.get(`${API}/quotes/q1`, () => HttpResponse.json(quote));

function renderSection(intake: IntakeData = INTAKE) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
    mutationCache: new MutationCache({ onError: reportMutationError }),
  });
  return render(
    <QueryClientProvider client={qc}>
      <EstimateSection intakeId="PR-1" quoteId={intake.quote_id ?? null} intake={intake} />
    </QueryClientProvider>,
  );
}

const skipButton = () => screen.getByRole('button', { name: /skip the independent estimate/i });

afterEach(() => vi.restoreAllMocks());

describe('EstimateSection', () => {
  it('shows the editor and an enabled opt-out in manual mode with a priced quote', async () => {
    server.use(unpricedEstimate, quoteHandler());
    renderSection();
    expect(await screen.findByText('Rack server')).toBeInTheDocument();
    await waitFor(() => expect(skipButton()).toBeEnabled());
  });

  it('offers no opt-out in agent mode', async () => {
    server.use(health('agent'), unpricedEstimate, quoteHandler());
    renderSection();
    expect(await screen.findByText('Rack server')).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('button', { name: /research prices/i })).toBeInTheDocument());
    expect(screen.queryByRole('button', { name: /skip the independent estimate/i })).not.toBeInTheDocument();
  });

  it('disables the opt-out with the reason when no quote can be loaded', async () => {
    server.use(unpricedEstimate);
    renderSection({ ...INTAKE, quote_id: null });
    expect(await screen.findByText('Rack server')).toBeInTheDocument();
    await waitFor(() => expect(skipButton()).toBeDisabled());
    expect(skipButton()).toHaveAttribute('title', expect.stringMatching(/no analysed quote/i));
    expect(screen.getByText(/no analysed quote/i)).toBeVisible();
  });

  it('disables the opt-out when the quote has no prices', async () => {
    server.use(unpricedEstimate, quoteHandler({
      ...QUOTE, extracted_data: { ...QUOTE.extracted_data, total_amount: null },
    }));
    renderSection();
    expect(await screen.findByText('Rack server')).toBeInTheDocument();
    await waitFor(() => expect(skipButton()).toBeDisabled());
    expect(skipButton()).toHaveAttribute('title', expect.stringMatching(/no prices/i));
  });

  it('confirms, then opts out through the intake update', async () => {
    let put: unknown = null;
    server.use(
      unpricedEstimate, quoteHandler(),
      http.put(`${API}/intake/PR-1`, async ({ request }) => {
        put = await request.json();
        return HttpResponse.json({
          id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'Widgets', status: 'draft',
          data: { ...INTAKE, price_basis: 'vendor_quote' },
          created_at: '2026-01-01', updated_at: '2026-01-01',
        });
      }),
    );
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderSection();
    await waitFor(() => expect(skipButton()).toBeEnabled());

    await userEvent.setup().click(skipButton());

    expect(window.confirm).toHaveBeenCalledWith(expect.stringMatching(/independent market research was not performed/i));
    await waitFor(() => expect(put).toEqual({ price_basis: 'vendor_quote', quote_id: 'q1' }));
  });

  it('does nothing when the confirmation is declined', async () => {
    let called = false;
    server.use(
      unpricedEstimate, quoteHandler(),
      http.put(`${API}/intake/PR-1`, () => { called = true; return HttpResponse.json({}); }),
    );
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    renderSection();
    await waitFor(() => expect(skipButton()).toBeEnabled());
    await userEvent.setup().click(skipButton());
    expect(called).toBe(false);
  });

  it('says so inside the summary when the opted-out quote has no prices', async () => {
    server.use(unpricedEstimate, quoteHandler({
      ...QUOTE, extracted_data: { ...QUOTE.extracted_data, total_amount: null, line_items: [] },
    }));
    renderSection({ ...INTAKE, price_basis: 'vendor_quote' });
    const region = await screen.findByRole('region', { name: /priced from the vendor quote/i });
    expect(region).toHaveTextContent(/the quote has no prices to price from/i);
  });

  it('replaces the editor with the vendor-quote summary when opted out', async () => {
    server.use(unpricedEstimate, quoteHandler());
    renderSection({ ...INTAKE, price_basis: 'vendor_quote' });
    expect(await screen.findByRole('region', { name: /priced from the vendor quote/i })).toBeInTheDocument();
    expect(screen.getByText('Acme')).toBeInTheDocument();
    expect(screen.getByTestId('quote-basis-total')).toHaveTextContent('$45,000.00');
    expect(screen.getByText(/based on vendor quote Q-77 from Acme, dated 2026-09-01/i)).toBeInTheDocument();
    expect(screen.queryByText('Rack server')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /skip the independent estimate/i })).not.toBeInTheDocument();
  });

  it('opts back in from the summary', async () => {
    let put: unknown = null;
    server.use(
      unpricedEstimate, quoteHandler(),
      http.put(`${API}/intake/PR-1`, async ({ request }) => {
        put = await request.json();
        return HttpResponse.json({
          id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'Widgets', status: 'draft',
          data: { ...INTAKE }, created_at: '2026-01-01', updated_at: '2026-01-01',
        });
      }),
    );
    renderSection({ ...INTAKE, price_basis: 'vendor_quote' });
    await userEvent.setup().click(await screen.findByRole('button', { name: /use an independent estimate instead/i }));
    await waitFor(() => expect(put).toEqual({ price_basis: 'independent_estimate' }));
  });

  it('summarises a supplied quote in place of the fetched one when opted out', async () => {
    server.use(unpricedEstimate, quoteHandler());
    const edited = { ...QUOTE.extracted_data, vendor_name: 'Edited Co', total_amount: 50000 };
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <EstimateSection intakeId="PR-1" quoteId="q1" intake={{ ...INTAKE, price_basis: 'vendor_quote' }} quote={edited} />
      </QueryClientProvider>,
    );
    const region = await screen.findByRole('region', { name: /priced from the vendor quote/i });
    expect(region).toHaveTextContent('Edited Co');
    expect(region).toHaveTextContent('$50,000.00');
    expect(region).not.toHaveTextContent('Acme');
  });

  it('shows the editor, not the summary, for an opted-out intake in agent mode', async () => {
    server.use(health('agent'), unpricedEstimate, quoteHandler());
    renderSection({ ...INTAKE, price_basis: 'vendor_quote' });
    expect(await screen.findByText('Rack server')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: /priced from the vendor quote/i })).not.toBeInTheDocument();
  });

  it('waits for the health check before showing the editor', async () => {
    server.use(
      http.get(`${API}/health`, async () => {
        await delay(200);
        return HttpResponse.json({
          status: 'healthy', version: '1.0.0', environment: 'test', checks: { api: true },
          llm_provider: 'gemini', research_mode: 'manual',
        });
      }),
      unpricedEstimate, quoteHandler(),
    );
    renderSection({ ...INTAKE, price_basis: 'vendor_quote' });
    expect(screen.queryByText('Rack server')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Loading')).toBeInTheDocument();
    expect(await screen.findByRole('region', { name: /priced from the vendor quote/i })).toBeInTheDocument();
    expect(screen.queryByText('Rack server')).not.toBeInTheDocument();
  });

  it('shows the editor once the health check answers for an intake priced by estimate', async () => {
    server.use(
      http.get(`${API}/health`, async () => {
        await delay(200);
        return HttpResponse.json({
          status: 'healthy', version: '1.0.0', environment: 'test', checks: { api: true },
          llm_provider: 'gemini', research_mode: 'manual',
        });
      }),
      unpricedEstimate, quoteHandler(),
    );
    renderSection();
    expect(screen.queryByText('Rack server')).not.toBeInTheDocument();
    expect(await screen.findByText('Rack server')).toBeInTheDocument();
  });

  it('says so, with a retry, when the health check fails', async () => {
    server.use(
      http.get(`${API}/health`, () => HttpResponse.json({ detail: 'down' }, { status: 500 })),
      unpricedEstimate, quoteHandler(),
    );
    renderSection();
    expect(await screen.findByText(/couldn't check how prices are researched/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
    expect(screen.queryByText('Rack server')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /skip the independent estimate/i })).not.toBeInTheDocument();
  });

  it('reports a refused opt-out', async () => {
    const { default: toast } = await import('react-hot-toast');
    const error = vi.spyOn(toast, 'error').mockImplementation(() => '');
    server.use(
      unpricedEstimate, quoteHandler(),
      http.put(`${API}/intake/PR-1`, () => HttpResponse.json(
        { detail: 'Prices are researched automatically here, so the independent estimate cannot be skipped.' },
        { status: 409 },
      )),
    );
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderSection();
    await waitFor(() => expect(skipButton()).toBeEnabled());
    await userEvent.setup().click(skipButton());
    await waitFor(() => expect(error).toHaveBeenCalledWith(expect.stringMatching(/researched automatically/i)));
    expect(error).toHaveBeenCalledTimes(1);
  });
});
