import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { delay, http, HttpResponse } from 'msw';
import { MemoryRouter, Routes, Route } from 'react-router';
import { MutationCache, QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../mocks/server';
import { makeEstimate, makeLine, makePricedLine } from '../mocks/estimate';
import { reportMutationError } from '@/lib/queryClient';
import { toast } from '@/lib/toast';
import App from '@/App';

const API = '*/api';

function intakeResponse(data: Record<string, unknown> = {}) {
  return {
    id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'X',
    status: 'draft', created_at: '2026-01-01', updated_at: '2026-01-01',
    data: {
      requisition_number: 'PR-1', procurement_name: 'X',
      contract_type: 'FFP', requirement_kind: 'supply', ...data,
    },
  };
}

const intakeHandler = (data: Record<string, unknown> = {}) =>
  http.get(`${API}/intake/PR-1`, () => HttpResponse.json(intakeResponse(data)));
const noEstimate = http.get(`${API}/estimates/PR-1`, () => new HttpResponse(null, { status: 404 }));
const estimateHandler = (estimate = makeEstimate()) =>
  http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(estimate));
// A realistic estimate endpoint: 404 until the seed call, the seeded estimate afterwards.
const seededEstimate = (estimate: ReturnType<typeof makeEstimate>, onSeed: (body: unknown) => void) => {
  let seeded = false;
  return [
    http.get(`${API}/estimates/PR-1`, () => seeded
      ? HttpResponse.json(estimate)
      : new HttpResponse(null, { status: 404 })),
    http.post(`${API}/estimates/PR-1/seed`, async ({ request }) => {
      onSeed(await request.json());
      seeded = true;
      return HttpResponse.json(estimate);
    }),
  ];
};
const noQuotes = http.get(`${API}/quotes`, () => HttpResponse.json({ quotes: [], total: 0 }));

// The client of the most recent render, for tests that look at or change the cache.
let qc: QueryClient;

function renderRoute(
  initialPath: string,
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } }),
) {
  qc = client;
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

  it('shows the Sourcing section on the Compliance step', async () => {
    server.use(intakeHandler({ current_step: 4 }), estimateHandler());
    renderRoute('/new/PR-1/compliance');
    expect(await screen.findByText('Sourcing (FAR Part 8)')).toBeInTheDocument();
    expect(screen.getByLabelText('I checked agency inventory')).toBeInTheDocument();
    expect(screen.getByText(/Compliance flags/i)).toBeInTheDocument();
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

describe('NewProcurement — intake that cannot be loaded', () => {
  it('shows an error when the first load fails', async () => {
    server.use(http.get(`${API}/intake/PR-1`, () => new HttpResponse(null, { status: 500 })), estimateHandler());
    renderRoute('/new/PR-1/estimate');
    expect(await screen.findByText(/couldn't load intake/i)).toBeInTheDocument();
  });

  it('keeps the page when a later refetch fails', async () => {
    server.use(intakeHandler(), estimateHandler());
    renderRoute('/new/PR-1/estimate');
    await screen.findByText('Rack server');

    server.use(http.get(`${API}/intake/PR-1`, () => new HttpResponse(null, { status: 500 })));
    await act(() => qc.invalidateQueries({ queryKey: ['intake', 'PR-1'] }));
    await waitFor(() => expect(qc.getQueryState(['intake', 'PR-1'])?.status).toBe('error'));

    expect(screen.getByText('Rack server')).toBeInTheDocument();
    expect(screen.queryByText(/couldn't load intake/i)).not.toBeInTheDocument();
  });
});

describe('NewProcurement — Intake step', () => {
  it('reports a save the backend refuses, once, and stays on the step', async () => {
    const error = vi.spyOn(toast, 'error').mockImplementation(() => '');
    let puts = 0;
    server.use(
      intakeHandler({ delivery_schedule: '2026-07-01' }), noEstimate,
      http.put(`${API}/intake/PR-1`, () => {
        puts += 1;
        return HttpResponse.json({ detail: [{ msg: 'bad value' }] }, { status: 422 });
      }),
    );
    // As in the app, failed mutations are reported by the client.
    renderRoute('/new/PR-1', new QueryClient({
      defaultOptions: { queries: { retry: false } },
      mutationCache: new MutationCache({ onError: reportMutationError }),
    }));

    await userEvent.click(await screen.findByRole('button', { name: /^next$/i }));

    await waitFor(() => expect(error).toHaveBeenCalledWith('Invalid input'));
    expect(error).toHaveBeenCalledOnce();
    expect(puts).toBe(1);
    expect(screen.getByText(/Procurement basics/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /enter items by hand/i })).not.toBeInTheDocument();
  });

  // A backend for a new intake: what the create and the update that follows were sent.
  function newIntakeBackend() {
    const sent: { post: Record<string, unknown> | null; put: Record<string, unknown> | null } = { post: null, put: null };
    server.use(
      noEstimate, noQuotes,
      http.post(`${API}/intake`, async ({ request }) => {
        sent.post = await request.json() as Record<string, unknown>;
        return HttpResponse.json(intakeResponse());
      }),
      http.put(`${API}/intake/PR-1`, async ({ request }) => {
        sent.put = await request.json() as Record<string, unknown>;
        return HttpResponse.json(intakeResponse({ ...sent.put, current_step: 2 }));
      }),
      // The Items step reads the intake again once it is on screen.
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(intakeResponse({ ...sent.put, current_step: 2 }))),
    );
    return sent;
  }

  it('creates a new intake without a kind while the kind is only the suggestion', async () => {
    const sent = newIntakeBackend();
    const user = userEvent.setup();
    renderRoute('/new');

    await user.type(screen.getByLabelText(/requisition number/i), 'PR-1');
    await user.type(screen.getByLabelText(/procurement name/i), 'Rack servers');
    await user.type(screen.getByLabelText(/delivery date/i), '2026-07-01');
    await user.click(screen.getByRole('button', { name: /^next$/i }));

    expect(await screen.findByRole('button', { name: /enter items by hand/i })).toBeInTheDocument();
    expect(sent.post).toEqual({ requisition_number: 'PR-1', procurement_name: 'Rack servers', contract_type: 'FFP' });
    // The update that follows carries the suggestion with its reason.
    expect(sent.put).toMatchObject({
      requirement_kind: 'supply', requirement_kind_reason: 'No service period or service terms found.',
    });
  });

  it('creates a new intake with the kind the person picked', async () => {
    const sent = newIntakeBackend();
    const user = userEvent.setup();
    renderRoute('/new');

    await user.type(screen.getByLabelText(/requisition number/i), 'PR-1');
    await user.type(screen.getByLabelText(/procurement name/i), 'Rack servers');
    await user.selectOptions(screen.getByLabelText(/requirement kind/i), 'service');
    await user.click(screen.getByLabelText(/no period of performance/i));
    await user.click(screen.getByRole('button', { name: /^next$/i }));

    expect(await screen.findByRole('button', { name: /enter items by hand/i })).toBeInTheDocument();
    expect(sent.post).toEqual({
      requisition_number: 'PR-1', procurement_name: 'Rack servers', contract_type: 'FFP', requirement_kind: 'service',
    });
    expect(sent.put).toMatchObject({ requirement_kind: 'service', requirement_kind_reason: null });
  });

  it('keeps legacy delivery text out of the save when a service leaves the date blank', async () => {
    let put: Record<string, unknown> | null = null;
    server.use(
      intakeHandler({
        requirement_kind: 'service', no_period_of_performance: true, delivery_schedule: '30 days ARO',
      }),
      noEstimate, noQuotes,
      http.put(`${API}/intake/PR-1`, async ({ request }) => {
        put = await request.json() as Record<string, unknown>;
        return HttpResponse.json(intakeResponse({ requirement_kind: 'service', current_step: 2 }));
      }),
    );
    renderRoute('/new/PR-1');

    await userEvent.click(await screen.findByRole('button', { name: /^next$/i }));

    expect(await screen.findByRole('button', { name: /enter items by hand/i })).toBeInTheDocument();
    expect(put).toMatchObject({ requirement_kind: 'service', current_step: 2 });
    expect(put).not.toHaveProperty('delivery_schedule');
  });

  // An intake that is there, with a name and a purpose: what the save of the step was sent.
  function storedIntakeBackend() {
    const sent: { put: Record<string, unknown> | null } = { put: null };
    server.use(
      intakeHandler({ procurement_name: 'Laptops', purpose: 'The old ones failed.', delivery_schedule: '2026-07-01' }),
      noEstimate, noQuotes,
      http.put(`${API}/intake/PR-1`, async ({ request }) => {
        sent.put = await request.json() as Record<string, unknown>;
        return HttpResponse.json(intakeResponse({ current_step: 2 }));
      }),
    );
    return sent;
  }

  // The workflow app may have given the intake a new title and reason since the
  // page was opened: a name and a purpose nobody typed here are not put back.
  it('sends neither the name nor the purpose of a stored intake that nobody changed on the page', async () => {
    const sent = storedIntakeBackend();
    const user = userEvent.setup();
    renderRoute('/new/PR-1');

    await user.type(await screen.findByLabelText(/^office/i), 'GSL');
    await user.click(screen.getByRole('button', { name: /^next$/i }));

    expect(await screen.findByRole('button', { name: /enter items by hand/i })).toBeInTheDocument();
    expect(sent.put).toMatchObject({ office: 'GSL', requisition_number: 'PR-1', current_step: 2 });
    expect(sent.put).not.toHaveProperty('procurement_name');
    expect(sent.put).not.toHaveProperty('purpose');
  });

  it('sends the name of a stored intake once it is changed on the page, and still not the purpose', async () => {
    const sent = storedIntakeBackend();
    const user = userEvent.setup();
    renderRoute('/new/PR-1');

    await user.type(await screen.findByLabelText(/procurement name/i), ' for the field crew');
    await user.click(screen.getByRole('button', { name: /^next$/i }));

    expect(await screen.findByRole('button', { name: /enter items by hand/i })).toBeInTheDocument();
    expect(sent.put).toMatchObject({ procurement_name: 'Laptops for the field crew' });
    expect(sent.put).not.toHaveProperty('purpose');
  });

  it('sends the purpose of a stored intake once it is changed on the page, even to nothing, and still not the name', async () => {
    const sent = storedIntakeBackend();
    const user = userEvent.setup();
    renderRoute('/new/PR-1');

    await user.clear(await screen.findByLabelText(/^purpose/i));
    await user.click(screen.getByRole('button', { name: /^next$/i }));

    expect(await screen.findByRole('button', { name: /enter items by hand/i })).toBeInTheDocument();
    expect(sent.put).toMatchObject({ purpose: '' });
    expect(sent.put).not.toHaveProperty('procurement_name');
  });

  it('sends neither when a name typed over is typed back as it was', async () => {
    const sent = storedIntakeBackend();
    const user = userEvent.setup();
    renderRoute('/new/PR-1');

    const name = await screen.findByLabelText(/procurement name/i);
    await user.type(name, 's');
    await user.type(name, '{Backspace}');
    await user.click(screen.getByRole('button', { name: /^next$/i }));

    expect(await screen.findByRole('button', { name: /enter items by hand/i })).toBeInTheDocument();
    expect(sent.put).not.toBeNull();
    expect(sent.put).not.toHaveProperty('procurement_name');
    expect(sent.put).not.toHaveProperty('purpose');
  });

  it('sends the name and the purpose of a new intake with its first save', async () => {
    const sent = newIntakeBackend();
    const user = userEvent.setup();
    renderRoute('/new');

    await user.type(screen.getByLabelText(/requisition number/i), 'PR-1');
    await user.type(screen.getByLabelText(/procurement name/i), 'Rack servers');
    await user.type(screen.getByLabelText(/delivery date/i), '2026-07-01');
    await user.click(screen.getByRole('button', { name: /^next$/i }));

    expect(await screen.findByRole('button', { name: /enter items by hand/i })).toBeInTheDocument();
    expect(sent.put).toMatchObject({ procurement_name: 'Rack servers', purpose: '' });
  });

  it('marks the intakes list out of date after a save', async () => {
    server.use(
      intakeHandler({ delivery_schedule: '2026-07-01' }), noEstimate, noQuotes,
      http.put(`${API}/intake/PR-1`, () => HttpResponse.json(intakeResponse({ current_step: 2 }))),
    );
    renderRoute('/new/PR-1');
    // The list as the dashboard loaded it earlier.
    qc.setQueryData(['intakes'], []);

    await userEvent.click(await screen.findByRole('button', { name: /^next$/i }));

    expect(await screen.findByRole('button', { name: /enter items by hand/i })).toBeInTheDocument();
    expect(qc.getQueryState(['intakes'])?.isInvalidated).toBe(true);
  });
});

describe('NewProcurement — Items step', () => {
  it('lets a draft saved before estimates existed reuse its chosen quote', async () => {
    let seeded: unknown = null;
    server.use(
      intakeHandler({ quote_id: 'q1', current_step: 4 }),
      ...seededEstimate(makeEstimate({ seeded_from_quote_id: 'q1' }), (b) => { seeded = b; }),
      http.get(`${API}/quotes`, () => HttpResponse.json({
        quotes: [{
          quote_id: 'q1', status: 'completed', filename: 'a.pdf', intake_id: 'PR-1',
          extracted_data: { vendor_name: 'X', currency: 'USD', line_items: [], confidence_score: 1 },
        }],
        total: 1,
      })),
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
      intakeHandler(), noQuotes,
      ...seededEstimate(makeEstimate({ lines: [] }), (b) => { seeded = b; }),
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
      intakeHandler(),
      ...seededEstimate(makeEstimate({ seeded_from_quote_id: 'q1' }), (b) => { seeded = b; }),
      http.get(`${API}/quotes`, () => HttpResponse.json({
        quotes: [{
          quote_id: 'q1', status: 'completed', filename: 'a.pdf', intake_id: 'PR-1',
          extracted_data: { vendor_name: 'X', currency: 'USD', line_items: [], confidence_score: 1 },
        }],
        total: 1,
      })),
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

  it('drops the kind notice once the kind is changed on the Intake step', async () => {
    // The person chose supply (no reason stored); the quote says service.
    let saved: Record<string, unknown> = { requirement_kind: 'supply', requirement_kind_reason: null };
    server.use(
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(intakeResponse(saved))),
      noEstimate,
      http.get(`${API}/quotes`, () => HttpResponse.json({
        quotes: [{
          quote_id: 'q1', status: 'completed', filename: 'a.pdf', intake_id: 'PR-1',
          extracted_data: {
            vendor_name: 'X', currency: 'USD', line_items: [], confidence_score: 1,
            requirement_kind: 'service', requirement_kind_reason: 'Annual subscription.',
          },
        }],
        total: 1,
      })),
      http.put(`${API}/intake/PR-1`, async ({ request }) => {
        saved = { ...saved, ...(await request.json() as Record<string, unknown>) };
        return HttpResponse.json(intakeResponse(saved));
      }),
    );
    // As in the app, a loaded intake is not refetched on its own for a while.
    renderRoute('/new/PR-1/items', new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
    }));
    // A checklist preview loaded on an earlier visit to the Generate step.
    qc.setQueryData(['intake', 'PR-1', 'checklist'], { entries: [] });
    const user = userEvent.setup();

    expect(await screen.findByText(/the quote looks like a service/i)).toBeInTheDocument();
    await user.click(screen.getByRole('link', { name: /change this on the intake step/i }));
    await user.selectOptions(await screen.findByLabelText(/requirement kind/i), 'service');
    await user.click(screen.getByLabelText(/no period of performance/i));
    await user.click(screen.getByRole('button', { name: /^next$/i }));

    expect(await screen.findByText('a.pdf')).toBeInTheDocument();
    expect(saved.requirement_kind).toBe('service');
    expect(screen.queryByText(/the quote looks like a/i)).not.toBeInTheDocument();
    expect(qc.getQueryState(['intake', 'PR-1', 'checklist'])?.isInvalidated).toBe(true);
  });
});

describe('NewProcurement — Items step, Next', () => {
  it('stays on Items, without an unhandled rejection, when saving the step fails', async () => {
    const unhandled = vi.fn();
    process.on('unhandledRejection', unhandled);
    try {
      let puts = 0;
      server.use(
        intakeHandler(), estimateHandler(), noQuotes,
        http.put(`${API}/intake/PR-1`, () => { puts += 1; return new HttpResponse(null, { status: 500 }); }),
      );
      renderRoute('/new/PR-1/items');

      await userEvent.click(await screen.findByRole('button', { name: /^next$/i }));

      await waitFor(() => expect(puts).toBe(1));
      // Next is disabled while the save is pending; enabled again means it settled.
      await waitFor(() => expect(screen.getByRole('button', { name: /^next$/i })).toBeEnabled());
      // A rejection nobody handled is reported after the current tasks finish.
      await new Promise((resolve) => setTimeout(resolve, 0));
      expect(unhandled).not.toHaveBeenCalled();
      expect(screen.getByRole('button', { name: /enter items by hand/i })).toBeInTheDocument();
      expect(screen.queryByText(/independent cost estimate/i)).not.toBeInTheDocument();
    } finally {
      process.off('unhandledRejection', unhandled);
    }
  });
});

describe('NewProcurement — Estimate step', () => {
  it('blocks Next until the estimate is ready', async () => {
    server.use(intakeHandler(), estimateHandler(makeEstimate({ lines: [makeLine()] })));
    renderRoute('/new/PR-1/estimate');
    await screen.findByText('Rack server');
    expect(screen.getByRole('button', { name: /^next$/i })).toBeDisabled();
  });

  const QUOTE_Q1 = {
    quote_id: 'q1', status: 'completed',
    extracted_data: {
      vendor_name: 'Acme', total_amount: 45000, currency: 'USD', confidence_score: 0.9, line_items: [],
    },
  };
  const quoteQ1 = http.get(`${API}/quotes/q1`, () => HttpResponse.json(QUOTE_Q1));

  it('lets an opted-out intake move on without a priced estimate', async () => {
    server.use(
      intakeHandler({ quote_id: 'q1', price_basis: 'vendor_quote' }),
      estimateHandler(makeEstimate({ lines: [makeLine()], ready: false })),
      quoteQ1,
    );
    renderRoute('/new/PR-1/estimate');
    expect(await screen.findByRole('region', { name: /priced from the vendor quote/i })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('button', { name: /^next$/i })).toBeEnabled());
  });

  it('keeps Next disabled for an opted-out intake whose quote has no prices', async () => {
    server.use(
      intakeHandler({ quote_id: 'q1', price_basis: 'vendor_quote' }),
      estimateHandler(makeEstimate({ lines: [makeLine()], ready: false })),
      http.get(`${API}/quotes/q1`, () => HttpResponse.json({
        ...QUOTE_Q1,
        extracted_data: { ...QUOTE_Q1.extracted_data, total_amount: null, line_items: [] },
      })),
    );
    renderRoute('/new/PR-1/estimate');
    await waitFor(() => expect(screen.getByRole('region', { name: /priced from the vendor quote/i })).toBeInTheDocument());
    expect(screen.getByText(/the quote has no prices to price from/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^next$/i })).toBeDisabled();
  });

  it('moves an opted-out intake on to Compliance', async () => {
    let put: any = null;
    server.use(
      intakeHandler({ quote_id: 'q1', price_basis: 'vendor_quote' }),
      estimateHandler(makeEstimate({ lines: [makeLine()], ready: false })),
      quoteQ1,
      http.put(`${API}/intake/PR-1`, async ({ request }) => {
        put = await request.json();
        return HttpResponse.json(intakeResponse({ quote_id: 'q1', price_basis: 'vendor_quote', current_step: 4 }));
      }),
    );
    renderRoute('/new/PR-1/estimate');
    const next = await screen.findByRole('button', { name: /^next$/i });
    await waitFor(() => expect(next).toBeEnabled());

    await userEvent.click(next);

    await waitFor(() => expect(screen.getByText(/Compliance flags/i)).toBeInTheDocument());
    expect(put).toEqual({ current_step: 4 });
  });

  it('keeps Next disabled while a switch back to an independent estimate is in flight', async () => {
    server.use(
      intakeHandler({ quote_id: 'q1', price_basis: 'vendor_quote' }),
      estimateHandler(makeEstimate({ lines: [makeLine()], ready: false })),
      quoteQ1,
      http.put(`${API}/intake/PR-1`, async () => {
        await delay(300);
        return HttpResponse.json(intakeResponse({ quote_id: 'q1', price_basis: 'independent_estimate' }));
      }),
    );
    renderRoute('/new/PR-1/estimate');
    await waitFor(() => expect(screen.getByRole('button', { name: /^next$/i })).toBeEnabled());

    await userEvent.click(screen.getByRole('button', { name: /use an independent estimate instead/i }));

    await waitFor(() => expect(screen.getByRole('button', { name: /^next$/i })).toBeDisabled());
    expect(screen.queryByText('Rack server')).not.toBeInTheDocument();
    expect(await screen.findByText('Rack server')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^next$/i })).toBeDisabled();
  });

  it('offers the opt-out on the Estimate step in manual mode', async () => {
    server.use(
      intakeHandler({ quote_id: 'q1' }),
      estimateHandler(makeEstimate({ lines: [makeLine()], ready: false })),
      quoteQ1,
    );
    renderRoute('/new/PR-1/estimate');
    await waitFor(() => expect(screen.getByRole('button', { name: /skip the independent estimate/i })).toBeEnabled());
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

describe('NewProcurement — Estimate step, saves in flight', () => {
  it('holds Next until an estimate change has been saved', async () => {
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => { release = resolve; });
    const ready = makeEstimate({ lines: [makePricedLine()] });
    server.use(
      intakeHandler(), estimateHandler(ready),
      http.patch(`${API}/estimates/PR-1/lines/l1`, async () => {
        await held;
        return HttpResponse.json(ready);
      }),
    );
    renderRoute('/new/PR-1/estimate');
    const user = userEvent.setup();

    await user.click(await screen.findByRole('button', { name: /show details for rack server/i }));
    expect(screen.getByRole('button', { name: /^next$/i })).toBeEnabled();
    await user.click(screen.getByRole('button', { name: /save item/i }));
    // The estimate on screen still says ready; only the save in flight holds Next.
    await waitFor(() => expect(screen.getByRole('button', { name: /^next$/i })).toBeDisabled());

    release();
    await waitFor(() => expect(screen.getByRole('button', { name: /^next$/i })).toBeEnabled());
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

  it('reloads the estimate when the backend says it is not ready', async () => {
    // The cached estimate says ready; the backend has since seen it change.
    let changed = false;
    server.use(
      intakeHandler({ current_step: 5 }),
      http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(makeEstimate(changed
        ? { lines: [makeLine()], revision: 2 }
        : { lines: [makePricedLine()] }))),
      http.post(`${API}/packages/generate`, () => {
        changed = true;
        return HttpResponse.json({ detail: 'The cost estimate is not ready.' }, { status: 409 });
      }),
    );
    // As in the app, a loaded estimate is not refetched on its own for a while,
    // so showing the Estimate step again does not reload it.
    renderRoute('/new/PR-1/generate', new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
    }));

    await userEvent.click(await screen.findByRole('button', { name: /^generate$/i }));

    expect(await screen.findByText(/independent cost estimate/i)).toBeInTheDocument();
    expect(await screen.findByText('Not priced')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^next$/i })).toBeDisabled();
  });

  it('previews the checklist for the intake as edited after going back', async () => {
    // A realistic backend: the checklist follows the saved intake.
    let saved: Record<string, unknown> = { current_step: 5, is_sole_source: false };
    let checklistCalls = 0;
    server.use(
      http.get(`${API}/intake/PR-1`, () => HttpResponse.json(intakeResponse(saved))),
      estimateHandler(makeEstimate({ lines: [makePricedLine()] })),
      http.put(`${API}/intake/PR-1`, async ({ request }) => {
        saved = { ...saved, ...(await request.json() as Record<string, unknown>) };
        return HttpResponse.json(intakeResponse(saved));
      }),
      http.get(`${API}/intake/PR-1/checklist`, () => {
        checklistCalls += 1;
        return HttpResponse.json({ entries: [saved.is_sole_source
          ? { key: 'sole_source', title: 'Sole source justification', source: 'generated', applies: true, status: 'will_generate' }
          : { key: 'sole_source', title: 'Sole source justification', source: 'generated', applies: false,
            status: 'not_applicable', reason: 'Not a sole-source procurement' }] });
      }),
    );
    // As in the app, a loaded preview is not refetched on its own for a while.
    renderRoute('/new/PR-1/generate', new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
    }));
    const user = userEvent.setup();

    expect(await screen.findByRole('heading', { name: 'Not applicable' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /^back$/i }));
    await user.click(await screen.findByRole('checkbox', { name: 'Sole source' }));
    await user.click(screen.getByRole('button', { name: /^next$/i }));

    expect(await screen.findByRole('heading', { name: 'Will be generated' })).toBeInTheDocument();
    expect(screen.queryByText(/not a sole-source procurement/i)).not.toBeInTheDocument();
    expect(checklistCalls).toBe(2);
  });

  it('sends only the intake and the PDF choice when generating', async () => {
    let body: unknown = null;
    server.use(
      intakeHandler({ current_step: 5, is_sole_source: true }),
      estimateHandler(makeEstimate({ lines: [makePricedLine()] })),
      http.post(`${API}/packages/generate`, async ({ request }) => {
        body = await request.json();
        // Only the request matters here; a refusal keeps the test inside the wizard.
        return HttpResponse.json({ detail: 'The cost estimate is not ready.' }, { status: 409 });
      }),
    );
    renderRoute('/new/PR-1/generate');

    await userEvent.click(await screen.findByRole('button', { name: /^generate$/i }));

    await waitFor(() => expect(body).toEqual({ intake_id: 'PR-1', convert_to_pdf: true }));
  });
});
