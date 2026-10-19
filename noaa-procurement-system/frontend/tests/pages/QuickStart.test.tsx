import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../mocks/server';
import { makeEstimate, makeLine, makePricedLine, makeSource } from '../mocks/estimate';
import QuickStart from '@/pages/QuickStart';
import { toast } from '@/lib/toast';

const API = '*/api';

const intakeResp = {
  id: 'PR-QS-1',
  requisition_number: 'PR-QS-1',
  procurement_name: 'Widgets',
  status: 'draft',
  data: {
    requisition_number: 'PR-QS-1',
    procurement_name: 'Widgets',
    contract_type: 'FFP',
    requirement_kind: 'supply',
    is_it_purchase: true,
    delivery_schedule: '2026-06-01',
    fisma_id: 'NOAA3500',
    contact_name: 'Jenny Fox',
    contact_phone: '720-582-3707',
    contact_email: 'jenny.fox@noaa.gov',
    office: 'NOAA Global Systems Laboratory',
    is_sole_source: false,
  },
  created_at: '2026-05-03T00:00:00',
  updated_at: '2026-05-03T00:00:00',
};

const uploadResp = {
  id: 'q-qs-1',
  filename: 'sample.pdf',
  file_size: 1024,
  mime_type: 'application/pdf',
  upload_path: '/tmp/x',
  status: 'uploaded',
};

const fullExtraction = {
  vendor_name: 'Acme',
  total_amount: 45000,
  currency: 'USD',
  line_items: [],
  period_start: '2026-06-01',
  period_end: '2027-05-31',
  confidence_score: 0.9,
};

// The client of the most recent render, for tests that look at or prime the cache.
let qc: QueryClient;

// Lets a test leave the page while the rest of the app stays mounted.
function LeaveButton() {
  const navigate = useNavigate();
  return <button type="button" onClick={() => navigate('/elsewhere')}>Leave</button>;
}

function withProviders(
  initialPath = '/quick-start',
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } }),
  pageProps: React.ComponentProps<typeof QuickStart> = {},
) {
  qc = client;
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialPath]}>
        <LeaveButton />
        <Routes>
          <Route path="/quick-start" element={<QuickStart {...pageProps} />} />
          <Route path="/new/:intakeId/items" element={<div>WIZARD ITEMS</div>} />
          <Route path="/packages/:id" element={<div>PACKAGE DETAILS</div>} />
          <Route path="/elsewhere" element={<div>ELSEWHERE</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

// Estimate handlers: the orchestrator seeds from the quote, then the review
// screen reads the estimate. `ready` controls whether Generate can enable.
function estimateHandlers(ready: boolean) {
  const estimate = makeEstimate({
    lines: [ready ? makePricedLine() : makeLine()],
    seeded_from_quote_id: 'q-qs-1',
  });
  return [
    http.post(`${API}/estimates/PR-QS-1/seed`, () => HttpResponse.json(estimate)),
    http.get(`${API}/estimates/PR-QS-1`, () => HttpResponse.json(estimate)),
  ];
}

function pdfFile() {
  return new File([new Uint8Array(1024)], 'sample.pdf', { type: 'application/pdf' });
}

// Everything up to the review screen except the estimate, with an intake that
// leaves no gaps to fill.
function reviewHandlers() {
  return [
    http.post(`${API}/intake`, () => HttpResponse.json(intakeResp)),
    http.post(`${API}/quotes/upload`, () => HttpResponse.json(uploadResp)),
    http.post(`${API}/quotes/q-qs-1/analyze`, () => HttpResponse.json({
      quote_id: 'q-qs-1', status: 'completed', extracted_data: fullExtraction,
    })),
    http.put(`${API}/intake/PR-QS-1`, () => HttpResponse.json(intakeResp)),
    http.get(`${API}/intake/PR-QS-1`, () => HttpResponse.json({
      ...intakeResp,
      data: {
        ...intakeResp.data,
        base_year_start: '2026-06-01',
        base_year_end: '2027-05-31',
        section_508_applicable: true,
      },
    })),
    http.get(`${API}/quotes/q-qs-1`, () => HttpResponse.json({
      quote_id: 'q-qs-1', status: 'completed', extracted_data: fullExtraction,
    })),
  ];
}

async function start() {
  await userEvent.type(screen.getByLabelText(/requisition/i), 'PR-QS-1');
  await userEvent.type(screen.getByLabelText(/procurement title/i), 'Widgets');
  await userEvent.upload(screen.getByTestId('quickstart-file-input'), pdfFile());
  await userEvent.click(screen.getByRole('button', { name: /^start$/i }));
}

type Body = Record<string, unknown>;

// A realistic intake endpoint: a PUT merges into what is stored and a GET
// returns it. Starts as the backend leaves a new quick-start intake, with the
// kind suggested from the title and the IT question unanswered.
function intakeBackend(extracted: object = fullExtraction) {
  const backend = {
    data: {
      requisition_number: 'PR-QS-1',
      procurement_name: 'Widgets',
      contract_type: 'FFP',
      requirement_kind: 'supply',
      requirement_kind_reason: 'No service period or service terms found.',
      is_it_purchase: null,
      fisma_id: 'NOAA3500',
    } as Body,
    puts: [] as Body[],
  };
  const handlers = [
    http.post(`${API}/intake`, () => HttpResponse.json({ ...intakeResp, data: backend.data })),
    http.post(`${API}/quotes/upload`, () => HttpResponse.json(uploadResp)),
    http.post(`${API}/quotes/q-qs-1/analyze`, () => HttpResponse.json({
      quote_id: 'q-qs-1', status: 'completed', extracted_data: extracted,
    })),
    http.get(`${API}/quotes/q-qs-1`, () => HttpResponse.json({
      quote_id: 'q-qs-1', status: 'completed', extracted_data: extracted,
    })),
    http.get(`${API}/intake/PR-QS-1`, () => HttpResponse.json({ ...intakeResp, data: backend.data })),
    http.put(`${API}/intake/PR-QS-1`, async ({ request }) => {
      const body = await request.json() as Body;
      backend.puts.push(body);
      backend.data = { ...backend.data, ...body };
      return HttpResponse.json({ ...intakeResp, data: backend.data });
    }),
  ];
  return Object.assign(backend, { handlers });
}

// The update that links the quote and carries the fields derived from it.
const derivedPut = (puts: Body[]) => puts.find((body) => 'quote_id' in body);

afterEach(() => vi.restoreAllMocks());

describe('QuickStart page — happy path', () => {
  it('orchestrates create → upload → analyze → review (severity ok)', async () => {
    server.use(
      http.post(`${API}/intake`, () => HttpResponse.json(intakeResp)),
      http.post(`${API}/quotes/upload`, () => HttpResponse.json(uploadResp)),
      http.post(`${API}/quotes/q-qs-1/analyze`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'completed', extracted_data: fullExtraction,
      })),
      http.put(`${API}/intake/PR-QS-1`, () => HttpResponse.json(intakeResp)),
      http.get(`${API}/intake/PR-QS-1`, () => HttpResponse.json(intakeResp)),
      http.get(`${API}/quotes/q-qs-1`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'completed', extracted_data: fullExtraction,
      })),
      ...estimateHandlers(true),
    );

    withProviders();
    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR-QS-1');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'Widgets');
    await userEvent.upload(screen.getByTestId('quickstart-file-input'), pdfFile());
    await userEvent.click(screen.getByRole('button', { name: /^start$/i }));

    expect(await screen.findByRole('heading', { name: /review and generate/i })).toBeVisible();
    // The estimate seeded from the quote is shown on the review screen.
    expect(await screen.findByText('Rack server')).toBeVisible();
    // 508 is a required user choice — Generate stays disabled until set.
    expect(screen.getByRole('button', { name: /generate package/i })).toBeDisabled();
    // Picking "No" requires a follow-up reason; pick Yes to enable directly.
    await userEvent.click(document.getElementById("rev-508-yes") as HTMLInputElement);
    await waitFor(() => expect(screen.getByRole('button', { name: /generate package/i })).toBeEnabled());
  });

  it('seeds the estimate from the uploaded quote, replacing any earlier one', async () => {
    let seeded: unknown = null;
    server.use(
      http.post(`${API}/intake`, () => HttpResponse.json(intakeResp)),
      http.post(`${API}/quotes/upload`, () => HttpResponse.json(uploadResp)),
      http.post(`${API}/quotes/q-qs-1/analyze`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'completed', extracted_data: fullExtraction,
      })),
      http.put(`${API}/intake/PR-QS-1`, () => HttpResponse.json(intakeResp)),
      http.get(`${API}/intake/PR-QS-1`, () => HttpResponse.json(intakeResp)),
      http.get(`${API}/quotes/q-qs-1`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'completed', extracted_data: fullExtraction,
      })),
      // Listed before the shared handlers so it wins for the seed request.
      http.post(`${API}/estimates/PR-QS-1/seed`, async ({ request }) => {
        seeded = await request.json();
        return HttpResponse.json(makeEstimate({ lines: [makeLine()], seeded_from_quote_id: 'q-qs-1' }));
      }),
      ...estimateHandlers(false),
    );

    withProviders();
    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR-QS-1');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'Widgets');
    await userEvent.upload(screen.getByTestId('quickstart-file-input'), pdfFile());
    await userEvent.click(screen.getByRole('button', { name: /^start$/i }));

    await screen.findByRole('heading', { name: /review and generate/i });
    expect(seeded).toEqual({ quote_id: 'q-qs-1', replace: true });
    // An unpriced estimate keeps Generate disabled even after the 508 answer.
    await userEvent.click(document.getElementById("rev-508-yes") as HTMLInputElement);
    expect(screen.getByRole('button', { name: /generate package/i })).toBeDisabled();
  });
});

describe('QuickStart page — after analysis', () => {
  it('links the quote to the intake straight away, not only at Generate', async () => {
    const backend = intakeBackend();
    server.use(...backend.handlers, ...estimateHandlers(false));

    withProviders();
    await start();

    await screen.findByRole('heading', { name: /review and generate/i });
    expect(derivedPut(backend.puts)).toMatchObject({ quote_id: 'q-qs-1', current_step: 3 });
    expect(derivedPut(backend.puts)).not.toHaveProperty('estimated_value');
  });

  it('suggests a service from the quote\'s period and derives no delivery date for it', async () => {
    const backend = intakeBackend();
    server.use(...backend.handlers, ...estimateHandlers(false));

    withProviders();
    await start();

    await screen.findByRole('heading', { name: /review and generate/i });
    // The kind is saved first, on its own, with the reason for it.
    expect(backend.puts[0]).toEqual({
      requirement_kind: 'service',
      requirement_kind_reason: 'The quote gives a service period 2026-06-01 to 2027-05-31.',
    });
    expect(derivedPut(backend.puts)).toMatchObject({ base_year_start: '2026-06-01', base_year_end: '2027-05-31' });
    expect(derivedPut(backend.puts)).not.toHaveProperty('delivery_schedule');
    expect(screen.getByLabelText(/requirement kind/i)).toHaveValue('service');
    expect(screen.getByText('The quote gives a service period 2026-06-01 to 2027-05-31.')).toBeInTheDocument();
  });

  it('derives the delivery date for a quote the extraction calls a supply', async () => {
    const backend = intakeBackend({
      ...fullExtraction, requirement_kind: 'supply', requirement_kind_reason: 'Hardware delivered once.',
    });
    server.use(...backend.handlers, ...estimateHandlers(false));

    withProviders();
    await start();

    await screen.findByRole('heading', { name: /review and generate/i });
    expect(backend.puts[0]).toEqual({ requirement_kind: 'supply', requirement_kind_reason: 'Hardware delivered once.' });
    expect(derivedPut(backend.puts)).toMatchObject({ delivery_schedule: '2026-06-01' });
    expect(screen.getByLabelText(/delivery date/i)).toHaveValue('2026-06-01');
  });

  it('opens the review screen even when the suggested kind cannot be saved', async () => {
    vi.spyOn(toast, 'error').mockImplementation(() => '');
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    const backend = intakeBackend();
    let uploads = 0;
    server.use(
      // Listed first so it wins: the update that carries only the kind fails.
      http.put(`${API}/intake/PR-QS-1`, async ({ request }) => {
        const body = await request.clone().json() as Body;
        return 'quote_id' in body ? undefined : new HttpResponse(null, { status: 500 });
      }),
      http.post(`${API}/quotes/upload`, () => { uploads += 1; return HttpResponse.json(uploadResp); }),
      ...backend.handlers,
      ...estimateHandlers(false),
    );

    withProviders();
    await start();

    expect(await screen.findByRole('heading', { name: /review and generate/i })).toBeVisible();
    expect(toast.error).not.toHaveBeenCalled();
    expect(uploads).toBe(1);
    // The intake is still the supply the backend suggested, so the fields
    // derived from the quote follow that, not the service the quote suggests.
    expect(screen.getByLabelText(/requirement kind/i)).toHaveValue('supply');
    expect(derivedPut(backend.puts)).toMatchObject({ delivery_schedule: '2026-06-01' });
  });

  it('continues in the wizard when the estimate cannot be prepared', async () => {
    server.use(
      http.post(`${API}/intake`, () => HttpResponse.json(intakeResp)),
      http.post(`${API}/quotes/upload`, () => HttpResponse.json(uploadResp)),
      http.post(`${API}/quotes/q-qs-1/analyze`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'completed', extracted_data: fullExtraction,
      })),
      http.put(`${API}/intake/PR-QS-1`, () => HttpResponse.json(intakeResp)),
      http.post(`${API}/estimates/PR-QS-1/seed`, () => new HttpResponse(null, { status: 500 })),
    );

    withProviders();
    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR-QS-1');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'Widgets');
    await userEvent.upload(screen.getByTestId('quickstart-file-input'), pdfFile());
    await userEvent.click(screen.getByRole('button', { name: /^start$/i }));

    // The intake exists, so the user is not dropped back on an empty form.
    expect(await screen.findByText(/wizard items/i)).toBeVisible();
  });
});

describe('QuickStart page — failed analysis', () => {
  it("redirects to /new/:intakeId/items when analyze returns status 'failed'", async () => {
    server.use(
      http.post(`${API}/intake`, () => HttpResponse.json(intakeResp)),
      http.post(`${API}/quotes/upload`, () => HttpResponse.json(uploadResp)),
      http.post(`${API}/quotes/q-qs-1/analyze`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'failed', error_message: 'pdf unreadable',
      })),
    );

    withProviders();
    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR-QS-1');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'Widgets');
    await userEvent.upload(screen.getByTestId('quickstart-file-input'), pdfFile());
    await userEvent.click(screen.getByRole('button', { name: /^start$/i }));

    expect(await screen.findByText(/wizard items/i)).toBeVisible();
  });
});

describe('QuickStart page — sparse extraction', () => {
  it('lands on review with gap markers and Generate disabled', async () => {
    const sparseExtraction = { ...fullExtraction, vendor_name: null };
    server.use(
      http.post(`${API}/intake`, () => HttpResponse.json(intakeResp)),
      http.post(`${API}/quotes/upload`, () => HttpResponse.json(uploadResp)),
      http.post(`${API}/quotes/q-qs-1/analyze`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'completed', extracted_data: sparseExtraction,
      })),
      http.put(`${API}/intake/PR-QS-1`, () => HttpResponse.json(intakeResp)),
      http.get(`${API}/intake/PR-QS-1`, () => HttpResponse.json(intakeResp)),
      http.get(`${API}/quotes/q-qs-1`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'completed', extracted_data: sparseExtraction,
      })),
      ...estimateHandlers(true),
    );

    withProviders();
    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR-QS-1');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'Widgets');
    await userEvent.upload(screen.getByTestId('quickstart-file-input'), pdfFile());
    await userEvent.click(screen.getByRole('button', { name: /^start$/i }));

    expect(await screen.findByRole('heading', { name: /review and generate/i })).toBeVisible();
    expect(screen.getByRole('button', { name: /generate package/i })).toBeDisabled();
    expect(screen.getByText(/extraction didn't find this/i)).toBeVisible();
  });
});

describe('QuickStart page — generate', () => {
  it('PUTs intake (with derived fields) → POSTs /packages/generate → navigates', async () => {
    let putIntakeBody: any = null;
    let generateBody: unknown = null;

    server.use(
      http.post(`${API}/intake`, () => HttpResponse.json(intakeResp)),
      http.post(`${API}/quotes/upload`, () => HttpResponse.json(uploadResp)),
      http.post(`${API}/quotes/q-qs-1/analyze`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'completed', extracted_data: fullExtraction,
      })),
      http.get(`${API}/intake/PR-QS-1`, () => HttpResponse.json({
        ...intakeResp,
        data: {
          ...intakeResp.data,
          estimated_value: '200.00',
          base_year_start: '2026-06-01',
          base_year_end: '2027-05-31',
          delivery_schedule: '2026-06-01',
          itia_number: '',
          ict_item_name: 'Widgets',
          system_name: 'Widgets',
          section_508_applicable: true,
          is_renewal: false,
          option_years: 0,
          current_step: 3,
          psc_code: '7025',
          naics_code: '334111',
          checked_agency_inventory: true,
        },
      })),
      ...estimateHandlers(true),
      http.get(`${API}/quotes/q-qs-1`, () => HttpResponse.json({
        quote_id: 'q-qs-1', status: 'completed', extracted_data: fullExtraction,
      })),
      http.put(`${API}/intake/PR-QS-1`, async ({ request }) => {
        putIntakeBody = await request.json();
        return HttpResponse.json(intakeResp);
      }),
      http.post(`${API}/packages/generate`, async ({ request }) => {
        generateBody = await request.json();
        return HttpResponse.json({
          id: 'pkg-1',
          intake_id: 'PR-QS-1',
          requisition_number: 'PR-QS-1',
          procurement_name: 'Widgets',
          status: 'completed',
          documents: [],
          validation_issues: [],
          validation_warnings: [],
          created_at: '2026-05-03T00:00:00',
        });
      }),
    );

    withProviders();
    await userEvent.type(screen.getByLabelText(/requisition/i), 'PR-QS-1');
    await userEvent.type(screen.getByLabelText(/procurement title/i), 'Widgets');
    await userEvent.upload(screen.getByTestId('quickstart-file-input'), pdfFile());
    await userEvent.click(screen.getByRole('button', { name: /^start$/i }));

    await screen.findByRole('heading', { name: /review and generate/i });
    // 508 is a required choice; pick one before generate.
    await userEvent.click(document.getElementById("rev-508-yes") as HTMLInputElement);
    await waitFor(() => expect(screen.getByRole('button', { name: /generate package/i })).toBeEnabled());
    await userEvent.click(screen.getByRole('button', { name: /generate package/i }));

    // Which documents to make is the backend's call: no include_sole_source.
    await waitFor(() => expect(generateBody).toEqual({ intake_id: 'PR-QS-1', convert_to_pdf: true }));
    expect(putIntakeBody).toMatchObject({
      // ITIA default follows the estimate total ($200.00 is under the threshold).
      itia_number: 'ITIA-0-26-0001',
      current_step: 3,
      quote_id: 'q-qs-1',
    });
    // The estimated value is derived by the backend and never sent by the client.
    expect(putIntakeBody).not.toHaveProperty('estimated_value');
    // The Sourcing section saves these itself; the review's snapshot must not overwrite them.
    for (const field of ['psc_code', 'psc_code_reason', 'naics_code', 'naics_code_reason',
      'salient_characteristics', 'salient_characteristics_reason',
      'checked_agency_inventory', 'checked_excess_property']) {
      expect(putIntakeBody).not.toHaveProperty(field);
    }
    expect(await screen.findByText(/package details/i)).toBeVisible();
  });

  it('goes from a new intake to Generate through the questions only the person can answer', async () => {
    const backend = intakeBackend();
    let generateBody: unknown = null;
    server.use(
      ...backend.handlers,
      ...estimateHandlers(true),
      http.post(`${API}/packages/generate`, async ({ request }) => {
        generateBody = await request.json();
        return HttpResponse.json({
          id: 'pkg-1', intake_id: 'PR-QS-1', requisition_number: 'PR-QS-1', procurement_name: 'Widgets',
          status: 'completed', documents: [], validation_issues: [], validation_warnings: [],
          created_at: '2026-05-03T00:00:00',
        });
      }),
    );
    const user = userEvent.setup();
    const generate = () => screen.getByRole('button', { name: /generate package/i });

    withProviders();
    await start();

    await screen.findByRole('heading', { name: /review and generate/i });
    await screen.findByText('Rack server');
    // Nobody has said whether this is an IT purchase yet.
    expect(screen.getByText(/confirm whether this is an IT purchase/i)).toBeInTheDocument();
    expect(generate()).toBeDisabled();
    await user.click(document.getElementById('rev-it-yes') as HTMLInputElement);
    await user.click(document.getElementById('rev-508-yes') as HTMLInputElement);
    expect(generate()).toBeDisabled();
    await user.click(document.getElementById('rev-ss-no') as HTMLInputElement);
    await waitFor(() => expect(generate()).toBeEnabled());
    await user.click(generate());

    await waitFor(() => expect(generateBody).toEqual({ intake_id: 'PR-QS-1', convert_to_pdf: true }));
    // The whole form is saved at Generate, the kind still as suggested.
    expect(backend.puts[backend.puts.length - 1]).toMatchObject({
      requirement_kind: 'service',
      requirement_kind_reason: 'The quote gives a service period 2026-06-01 to 2027-05-31.',
      is_it_purchase: true,
      section_508_applicable: true,
      is_sole_source: false,
      base_year_start: '2026-06-01',
      base_year_end: '2027-05-31',
      quote_id: 'q-qs-1',
    });
    expect(await screen.findByText(/package details/i)).toBeVisible();
  });
});

// An intake id can be used again after a delete, or by a second attempt.
describe('QuickStart page — intake cached under a reused intake id', () => {
  it('fills the review form from the new intake, not the cached one', async () => {
    const backend = intakeBackend();
    server.use(...backend.handlers, ...estimateHandlers(true));
    // As in the app, a loaded intake is not refetched on its own for a while.
    withProviders('/quick-start', new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
    }));
    qc.setQueryData(['intake', 'PR-QS-1'], {
      ...intakeResp,
      data: { ...intakeResp.data, procurement_name: 'Earlier attempt', is_it_purchase: false, is_sole_source: true },
    });
    await start();

    await screen.findByRole('heading', { name: /review and generate/i });
    expect(screen.getByLabelText(/procurement title/i)).toHaveValue('Widgets');
    expect(screen.queryByDisplayValue('Earlier attempt')).not.toBeInTheDocument();
    // The earlier attempt's answers are not carried over either.
    expect(document.getElementById('rev-it-no')).not.toBeChecked();
    expect(document.getElementById('rev-ss-yes')).not.toBeChecked();
  });
});

describe('QuickStart page — estimate not ready at Generate', () => {
  it('says so and reloads the estimate', async () => {
    vi.spyOn(toast, 'error').mockImplementation(() => '');
    // The cached estimate says ready; the backend has since seen it change.
    let changed = false;
    server.use(
      ...reviewHandlers(),
      http.post(`${API}/estimates/PR-QS-1/seed`, () =>
        HttpResponse.json(makeEstimate({ lines: [makePricedLine()] }))),
      http.get(`${API}/estimates/PR-QS-1`, () => HttpResponse.json(makeEstimate(changed
        ? { lines: [makeLine()], revision: 2 }
        : { lines: [makePricedLine()] }))),
      http.post(`${API}/packages/generate`, () => {
        changed = true;
        return HttpResponse.json({ detail: 'The cost estimate changed. Review it again.' }, { status: 409 });
      }),
    );
    // As in the app, a loaded estimate is not refetched on its own for a while.
    withProviders('/quick-start', new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
    }));
    await start();

    await screen.findByRole('heading', { name: /review and generate/i });
    await waitFor(() => expect(screen.getByRole('button', { name: /generate package/i })).toBeEnabled());
    await userEvent.click(screen.getByRole('button', { name: /generate package/i }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('The cost estimate changed. Review it again.'));
    expect(await screen.findByText(/finish the cost estimate to enable generate/i)).toBeInTheDocument();
    expect(screen.getByText('Not priced')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /generate package/i })).toBeDisabled();
  });
});

// An intake id can be used again after a delete, and the new intake's estimate
// starts again at revision 1.
describe('QuickStart page — estimate cached under a reused intake id', () => {
  const stale = makeEstimate({
    intake_id: 'PR-QS-1', lines: [makePricedLine({ description: 'Old line' })], revision: 9,
  });

  it('is not shown for the new intake', async () => {
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => { release = resolve; });
    server.use(
      ...reviewHandlers(),
      http.post(`${API}/estimates/PR-QS-1/seed`, () => HttpResponse.json(makeEstimate())),
      http.get(`${API}/estimates/PR-QS-1`, async () => {
        await held;
        return HttpResponse.json(makeEstimate());
      }),
    );
    withProviders();
    qc.setQueryData(['estimate', 'PR-QS-1'], stale);
    await start();

    await screen.findByRole('heading', { name: /review and generate/i });
    expect(screen.queryByText('Old line')).not.toBeInTheDocument();
    release();
    expect(await screen.findByText('Rack server')).toBeInTheDocument();
  });

  it('is dropped when quick-start hands over to the wizard', async () => {
    server.use(
      ...reviewHandlers(),
      http.post(`${API}/estimates/PR-QS-1/seed`, () => new HttpResponse(null, { status: 500 })),
    );
    withProviders();
    qc.setQueryData(['estimate', 'PR-QS-1'], stale);
    qc.setQueryData(['intake', 'PR-QS-1'], intakeResp);
    await start();

    expect(await screen.findByText(/wizard items/i)).toBeVisible();
    expect(qc.getQueryData(['estimate', 'PR-QS-1'])).toBeUndefined();
    // The wizard must load the new intake, not show the one cached under its id.
    expect(qc.getQueryData(['intake', 'PR-QS-1'])).toBeUndefined();
  });
});

describe('QuickStart page — agent research', () => {
  const agentHealth = () => http.get(`${API}/health`, () => HttpResponse.json({
    status: 'healthy', version: '1.0.0', environment: 'test', checks: { api: true },
    llm_provider: 'gemini', research_mode: 'agent',
  }));
  // What seeding returns in agent mode, and what a later read finds.
  const researching = makeEstimate({
    lines: [makeLine({ research_status: 'running' })], seeded_from_quote_id: 'q-qs-1',
  });
  const researched = makeEstimate({
    lines: [makePricedLine({ research_status: 'done', sources: [makeSource({ found_by: 'agent' })] })],
    seeded_from_quote_id: 'q-qs-1', revision: 2,
  });
  // Check on research every few milliseconds instead of every two seconds.
  const fastWait = { researchWait: { pollMs: 20 } };
  const researchHint = /looking up independent prices for each item/i;

  it('shows the research step, then opens the review screen with the priced estimate', async () => {
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => { release = resolve; });
    server.use(
      agentHealth(),
      ...reviewHandlers(),
      http.post(`${API}/estimates/PR-QS-1/seed`, () => HttpResponse.json(researching)),
      http.get(`${API}/estimates/PR-QS-1`, async () => {
        await held;
        return HttpResponse.json(researched);
      }),
    );
    withProviders('/quick-start', undefined, fastWait);
    await start();

    // The hint shows only while the research step is the active one.
    expect(await screen.findByText(researchHint)).toBeVisible();
    expect(screen.getByText('Researching prices')).toBeVisible();
    expect(screen.queryByRole('heading', { name: /review and generate/i })).not.toBeInTheDocument();

    release();
    expect(await screen.findByRole('heading', { name: /review and generate/i })).toBeVisible();
    expect(await screen.findByText(/estimate is ready/i)).toBeVisible();
    expect(screen.getByText('$100.00 each')).toBeVisible();
  });

  it('saves the intake and links the quote before it waits for research', async () => {
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => { release = resolve; });
    const events: string[] = [];
    const puts: Body[] = [];
    server.use(
      agentHealth(),
      // Listed before the shared handlers so it wins for the intake update.
      http.put(`${API}/intake/PR-QS-1`, async ({ request }) => {
        events.push('save');
        puts.push(await request.json() as Body);
        return HttpResponse.json(intakeResp);
      }),
      ...reviewHandlers(),
      http.post(`${API}/estimates/PR-QS-1/seed`, () => HttpResponse.json(researching)),
      http.get(`${API}/estimates/PR-QS-1`, async () => {
        events.push('check');
        await held;
        return HttpResponse.json(researched);
      }),
    );
    withProviders('/quick-start', undefined, fastWait);
    await start();

    await waitFor(() => expect(events).toContain('check'));
    // Still waiting on research: a reload now must find a complete draft.
    expect(screen.getByText(researchHint)).toBeVisible();
    // Two saves, the suggested kind and then the derived fields, before any check.
    expect(events.slice(0, 3)).toEqual(['save', 'save', 'check']);
    expect(derivedPut(puts)).toMatchObject({ quote_id: 'q-qs-1', current_step: 3 });

    release();
    await screen.findByRole('heading', { name: /review and generate/i });
  });

  it('stops checking on research and does nothing more once the user leaves the page', async () => {
    vi.spyOn(toast, 'error').mockImplementation(() => '');
    let checks = 0;
    let saves = 0;
    server.use(
      agentHealth(),
      http.put(`${API}/intake/PR-QS-1`, () => {
        saves += 1;
        return HttpResponse.json(intakeResp);
      }),
      ...reviewHandlers(),
      http.post(`${API}/estimates/PR-QS-1/seed`, () => HttpResponse.json(researching)),
      http.get(`${API}/estimates/PR-QS-1`, () => {
        checks += 1;
        return HttpResponse.json(researching);
      }),
    );
    withProviders('/quick-start', undefined, fastWait);
    await start();
    await screen.findByText(researchHint);
    await waitFor(() => expect(checks).toBeGreaterThan(0));

    await userEvent.click(screen.getByRole('button', { name: 'Leave' }));
    expect(await screen.findByText('ELSEWHERE')).toBeVisible();
    // A check already on its way may still land.
    await new Promise((resolve) => setTimeout(resolve, 50));
    const settled = checks;
    await new Promise((resolve) => setTimeout(resolve, 150));

    expect(checks).toBe(settled);
    // The suggested kind and the derived fields, both saved before the wait.
    expect(saves).toBe(2);
    expect(screen.getByText('ELSEWHERE')).toBeVisible();
    expect(toast.error).not.toHaveBeenCalled();
  });
});
