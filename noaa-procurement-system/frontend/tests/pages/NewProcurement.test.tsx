import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { MemoryRouter, Routes, Route } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../mocks/server';
import { makeEstimate, makeLine, makePricedLine } from '../mocks/estimate';
import App from '@/App';

const API = '*/api';

function intakeResponse(data: Record<string, unknown> = {}) {
  return {
    id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'X',
    status: 'draft', created_at: '2026-01-01', updated_at: '2026-01-01',
    data: {
      requisition_number: 'PR-1', procurement_name: 'X',
      contract_type: 'FFP', requirement_type: 'IT', ...data,
    },
  };
}

const intakeHandler = (data: Record<string, unknown> = {}) =>
  http.get(`${API}/intake/PR-1`, () => HttpResponse.json(intakeResponse(data)));
const noEstimate = http.get(`${API}/estimates/PR-1`, () => new HttpResponse(null, { status: 404 }));
const estimateHandler = (estimate = makeEstimate()) =>
  http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(estimate));
const noQuotes = http.get(`${API}/quotes`, () => HttpResponse.json({ quotes: [], total: 0 }));

function renderRoute(initialPath: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route path="/*" element={<App />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => vi.restoreAllMocks());

describe('NewProcurement routing', () => {
  it('renders the IntakeForm on /new', () => {
    renderRoute('/new');
    expect(screen.getByText(/Procurement basics/i)).toBeInTheDocument();
  });

  it('no longer asks for an estimated value on the Intake step', () => {
    renderRoute('/new');
    expect(screen.queryByLabelText(/estimated value/i)).not.toBeInTheDocument();
  });

  it('renders the Items step on /new/:id/items', async () => {
    server.use(intakeHandler(), noEstimate, noQuotes);
    renderRoute('/new/PR-1/items');
    expect(await screen.findByRole('button', { name: /enter items by hand/i })).toBeInTheDocument();
  });

  it('redirects the old /quotes URL to Items', async () => {
    server.use(intakeHandler(), noEstimate, noQuotes);
    renderRoute('/new/PR-1/quotes');
    expect(await screen.findByRole('button', { name: /enter items by hand/i })).toBeInTheDocument();
  });

  it('renders the Estimate step on /new/:id/estimate', async () => {
    server.use(intakeHandler(), estimateHandler());
    renderRoute('/new/PR-1/estimate');
    expect(await screen.findByText(/independent cost estimate/i)).toBeInTheDocument();
    expect(screen.getByText('Rack server')).toBeInTheDocument();
  });

  it('renders the ComplianceForm on /new/:id/compliance', async () => {
    server.use(intakeHandler({ current_step: 4 }), estimateHandler());
    renderRoute('/new/PR-1/compliance');
    await waitFor(() => expect(screen.getByText(/Compliance flags/i)).toBeInTheDocument());
  });

  it.each(['estimate', 'compliance', 'generate'])(
    'sends /%s back to Items when the intake has no estimate',
    async (path) => {
      server.use(intakeHandler(), noEstimate, noQuotes);
      renderRoute(`/new/PR-1/${path}`);
      expect(await screen.findByRole('button', { name: /enter items by hand/i })).toBeInTheDocument();
    },
  );
});

describe('NewProcurement — estimate that cannot be loaded', () => {
  it('shows an error with a retry, and does not fall back to Items', async () => {
    let calls = 0;
    server.use(
      intakeHandler(),
      http.get(`${API}/estimates/PR-1`, () => {
        calls += 1;
        return calls === 1
          ? new HttpResponse(null, { status: 500 })
          : HttpResponse.json(makeEstimate());
      }),
    );
    renderRoute('/new/PR-1/estimate');

    expect(await screen.findByText(/couldn't load the cost estimate/i)).toBeInTheDocument();
    // Offering "Use this quote" here could seed over an estimate that exists.
    expect(screen.queryByRole('button', { name: /enter items by hand/i })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /retry/i }));
    expect(await screen.findByText('Rack server')).toBeInTheDocument();
  });

  it('applies on the Items step too', async () => {
    server.use(
      intakeHandler(), noQuotes,
      http.get(`${API}/estimates/PR-1`, () => new HttpResponse(null, { status: 500 })),
    );
    renderRoute('/new/PR-1/items');
    expect(await screen.findByText(/couldn't load the cost estimate/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /enter items by hand/i })).not.toBeInTheDocument();
  });
});

describe('NewProcurement — Items step', () => {
  it('lets a draft saved before estimates existed reuse its chosen quote', async () => {
    let seeded: unknown = null;
    server.use(
      intakeHandler({ quote_id: 'q1', current_step: 4 }), noEstimate,
      http.get(`${API}/quotes`, () => HttpResponse.json({
        quotes: [{
          quote_id: 'q1', status: 'completed', filename: 'a.pdf', intake_id: 'PR-1',
          extracted_data: { vendor_name: 'X', currency: 'USD', line_items: [], confidence_score: 1 },
        }],
        total: 1,
      })),
      http.post(`${API}/estimates/PR-1/seed`, async ({ request }) => {
        seeded = await request.json();
        return HttpResponse.json(makeEstimate({ seeded_from_quote_id: 'q1' }));
      }),
      http.put(`${API}/intake/PR-1`, () => HttpResponse.json(intakeResponse({ quote_id: 'q1', current_step: 3 }))),
    );
    // The old step-4 URL was Generate; the draft is sent to Items.
    renderRoute('/new/PR-1/generate');

    await userEvent.click(await screen.findByRole('button', { name: /use this quote/i }));

    expect(await screen.findByText(/independent cost estimate/i)).toBeInTheDocument();
    expect(seeded).toEqual({ quote_id: 'q1', replace: true });
  });

  it('"Enter items by hand" seeds an empty estimate and moves to Estimate', async () => {
    let seeded: unknown = null;
    let put: any = null;
    server.use(
      intakeHandler(), noEstimate, noQuotes,
      http.post(`${API}/estimates/PR-1/seed`, async ({ request }) => {
        seeded = await request.json();
        return HttpResponse.json(makeEstimate({ lines: [] }));
      }),
      http.put(`${API}/intake/PR-1`, async ({ request }) => {
        put = await request.json();
        return HttpResponse.json(intakeResponse({ current_step: 3 }));
      }),
    );
    renderRoute('/new/PR-1/items');

    await userEvent.click(await screen.findByRole('button', { name: /enter items by hand/i }));

    expect(await screen.findByText(/independent cost estimate/i)).toBeInTheDocument();
    expect(seeded).toEqual({ replace: false });
    expect(put).toEqual({ current_step: 3 });
  });

  it('"Use this quote" seeds the estimate from the quote and moves to Estimate', async () => {
    let seeded: unknown = null;
    let put: any = null;
    server.use(
      intakeHandler(), noEstimate,
      http.get(`${API}/quotes`, () => HttpResponse.json({
        quotes: [{
          quote_id: 'q1', status: 'completed', filename: 'a.pdf', intake_id: 'PR-1',
          extracted_data: { vendor_name: 'X', currency: 'USD', line_items: [], confidence_score: 1 },
        }],
        total: 1,
      })),
      http.post(`${API}/estimates/PR-1/seed`, async ({ request }) => {
        seeded = await request.json();
        return HttpResponse.json(makeEstimate({ seeded_from_quote_id: 'q1' }));
      }),
      http.put(`${API}/intake/PR-1`, async ({ request }) => {
        put = await request.json();
        return HttpResponse.json(intakeResponse({ quote_id: 'q1', current_step: 3 }));
      }),
    );
    renderRoute('/new/PR-1/items');

    await userEvent.click(await screen.findByRole('button', { name: /use this quote/i }));

    expect(await screen.findByText(/independent cost estimate/i)).toBeInTheDocument();
    expect(seeded).toEqual({ quote_id: 'q1', replace: true });
    expect(put).toEqual({ quote_id: 'q1', current_step: 3 });
  });

  it('asks before replacing an estimate that already has lines', async () => {
    let seeded = false;
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    server.use(
      intakeHandler(), estimateHandler(makeEstimate({ lines: [makePricedLine()] })),
      http.get(`${API}/quotes`, () => HttpResponse.json({
        quotes: [{
          quote_id: 'q1', status: 'completed', filename: 'a.pdf', intake_id: 'PR-1',
          extracted_data: { vendor_name: 'X', currency: 'USD', line_items: [], confidence_score: 1 },
        }],
        total: 1,
      })),
      http.post(`${API}/estimates/PR-1/seed`, () => { seeded = true; return HttpResponse.json(makeEstimate()); }),
    );
    renderRoute('/new/PR-1/items');

    await userEvent.click(await screen.findByRole('button', { name: /use this quote/i }));

    expect(window.confirm).toHaveBeenCalledOnce();
    expect(seeded).toBe(false);
    expect(screen.getByRole('button', { name: /enter items by hand/i })).toBeInTheDocument();
  });
});

describe('NewProcurement — Estimate step', () => {
  it('blocks Next until the estimate is ready', async () => {
    server.use(intakeHandler(), estimateHandler(makeEstimate({ lines: [makeLine()] })));
    renderRoute('/new/PR-1/estimate');
    await screen.findByText('Rack server');
    expect(screen.getByRole('button', { name: /^next$/i })).toBeDisabled();
  });

  it('moves to Compliance when the estimate is ready', async () => {
    let put: any = null;
    server.use(
      intakeHandler(), estimateHandler(makeEstimate({ lines: [makePricedLine()] })),
      http.put(`${API}/intake/PR-1`, async ({ request }) => {
        put = await request.json();
        return HttpResponse.json(intakeResponse({ current_step: 4 }));
      }),
    );
    renderRoute('/new/PR-1/estimate');

    await userEvent.click(await screen.findByRole('button', { name: /^next$/i }));

    await waitFor(() => expect(screen.getByText(/Compliance flags/i)).toBeInTheDocument());
    expect(put).toEqual({ current_step: 4 });
  });
});

describe('NewProcurement — Generate step', () => {
  it('returns to Estimate with a message when the backend says the estimate is not ready', async () => {
    server.use(
      intakeHandler({ current_step: 5 }), estimateHandler(makeEstimate({ lines: [makePricedLine()] })),
      http.post(`${API}/packages/generate`, () =>
        HttpResponse.json({ detail: 'The cost estimate is not ready.' }, { status: 409 })),
    );
    renderRoute('/new/PR-1/generate');

    await userEvent.click(await screen.findByRole('button', { name: /^generate$/i }));

    expect(await screen.findByText(/independent cost estimate/i)).toBeInTheDocument();
  });
});
