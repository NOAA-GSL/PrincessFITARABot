import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { delay, http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../../mocks/server';
import { makeEstimate, makeLine, makePricedLine } from '../../mocks/estimate';
import { QuickStartReview } from '@/components/quickstart/QuickStartReview';
import type { EstimateResponse, IntakeData, ExtractedQuoteData } from '@/types';

const API = '*/api';

const intakeFull: IntakeData = {
  requisition_number: 'PR-1',
  procurement_name: 'Widgets',
  contract_type: 'FFP',
  requirement_kind: 'service',
  requirement_kind_reason: 'Suggested from the quote.',
  is_it_purchase: true,
  current_step: 3,
  ird_number: '',
  ict_item_name: 'Widgets',
  system_name: 'Widgets',
  estimated_value: '200.00',
  base_year_start: '2026-06-01',
  base_year_end: '2027-05-31',
  delivery_schedule: '2026-06-01',
  itia_number: '',
  fisma_id: 'NOAA3500',
  contact_name: 'Jenny Fox',
  contact_phone: '720-582-3707',
  contact_email: 'jenny.fox@noaa.gov',
  office: 'NOAA Global Systems Laboratory',
  section_508_applicable: true,
  is_renewal: false,
  is_sole_source: false,
  option_years: 0,
};

const quoteFull: ExtractedQuoteData = {
  vendor_name: 'Acme',
  total_amount: 45000,
  currency: 'USD',
  line_items: [],
  period_start: '2026-06-01',
  period_end: '2027-05-31',
  confidence_score: 0.9,
};

const readyEstimate = makeEstimate({ lines: [makePricedLine()] }); // total $200.00
const unreadyEstimate = makeEstimate({ lines: [makeLine()] });

function renderReview(
  props: Partial<React.ComponentProps<typeof QuickStartReview>> = {},
  estimate: EstimateResponse = readyEstimate,
) {
  server.use(http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(estimate)));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  // Lets a test change the estimate after mount, as an edit in the editor would.
  setEstimate = (next) => act(() => { qc.setQueryData(['estimate', 'PR-1'], next); });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <QuickStartReview
          intakeId="PR-1"
          quoteId="q1"
          intake={intakeFull}
          quote={quoteFull}
          gaps={[]}
          onGenerate={vi.fn()}
          isGenerating={false}
          {...props}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

let setEstimate: (next: EstimateResponse) => void = () => {};

const generateButton = () => screen.getByRole('button', { name: /generate package/i });

const intakeResponse = (data: IntakeData) => ({
  id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'Widgets', status: 'draft',
  data, created_at: '2026-01-01', updated_at: '2026-01-01',
});

// An answer saved from the review comes back merged into the intake. Set up
// before each test, so a handler the test adds takes precedence.
beforeEach(() => server.use(http.put(`${API}/intake/PR-1`, async ({ request }) =>
  HttpResponse.json(intakeResponse({ ...intakeFull, ...(await request.json() as Partial<IntakeData>) })))));

// A realistic backend for the checklist: the intake keeps what is saved to it,
// and Section 508 and the sole-source justification follow the stored answers.
function checklistBackend(initial: IntakeData) {
  const entry = (key: string, title: string, applies: boolean, reason: string) => ({
    key, title, source: 'generated', applies, status: applies ? 'will_generate' : 'not_applicable',
    ...(applies ? {} : { reason }),
  });
  const backend = {
    data: initial,
    puts: [] as Partial<IntakeData>[],
    checklistCalls: 0,
    /** A save waits for this; replace it with a pending promise to hold saves back. */
    hold: Promise.resolve(),
  };
  const handlers = [
    http.put(`${API}/intake/PR-1`, async ({ request }) => {
      const body = await request.json() as Partial<IntakeData>;
      backend.puts.push(body);
      await backend.hold;
      backend.data = { ...backend.data, ...body };
      return HttpResponse.json(intakeResponse(backend.data));
    }),
    http.get(`${API}/intake/PR-1/checklist`, () => {
      backend.checklistCalls += 1;
      return HttpResponse.json({ entries: [
        entry('section_508', 'Section 508 determination', backend.data.is_it_purchase === true, 'Not an IT purchase'),
        entry('sole_source', 'Sole source justification', backend.data.is_sole_source === true, 'Not a sole-source procurement'),
      ] });
    }),
  ];
  return Object.assign(backend, { handlers });
}

// A group of the checklist preview is its title and the list under it.
const previewGroup = (title: string) => within(screen.getByRole('heading', { level: 3, name: title }).parentElement!);

describe('QuickStartReview', () => {
  it('renders the intake, estimate and quote cards', async () => {
    renderReview();
    // Multiple inputs hold 'Widgets' (procurement_name, ict_item_name, system_name) — assert all are present.
    expect(screen.getAllByDisplayValue('Widgets').length).toBeGreaterThanOrEqual(3);
    expect(screen.getByDisplayValue('Acme')).toBeInTheDocument();
    expect(await screen.findByText('Rack server')).toBeInTheDocument();
  });

  it('shows the estimate total as a read-only estimated value', async () => {
    renderReview();
    const field = screen.getByLabelText(/estimated value/i);
    await waitFor(() => expect(field).toHaveValue('$200.00'));
    expect(field).toBeDisabled();
  });

  it('enables Generate when there are no gaps and the estimate is ready', async () => {
    renderReview();
    await waitFor(() => expect(generateButton()).toBeEnabled());
  });

  it('keeps Generate disabled while the estimate is not ready', async () => {
    renderReview({}, unreadyEstimate);
    await screen.findByText('Rack server');
    expect(generateButton()).toBeDisabled();
    expect(screen.getByText(/finish the cost estimate to enable generate/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/estimated value/i)).toHaveValue('');
  });

  it('holds Generate until an estimate change has been saved', async () => {
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => { release = resolve; });
    renderReview();
    server.use(http.patch(`${API}/estimates/PR-1/lines/l1`, async () => {
      await held;
      return HttpResponse.json(readyEstimate);
    }));
    const user = userEvent.setup();
    await waitFor(() => expect(generateButton()).toBeEnabled());

    await user.click(screen.getByRole('button', { name: /show details for rack server/i }));
    await user.click(screen.getByRole('button', { name: /save item/i }));
    // The estimate on screen still says ready; only the save in flight holds Generate.
    await waitFor(() => expect(generateButton()).toBeDisabled());

    release();
    await waitFor(() => expect(generateButton()).toBeEnabled());
  });

  it('disables Generate when a service has no base-year dates', async () => {
    renderReview({ intake: { ...intakeFull, base_year_start: null, base_year_end: null } });
    await screen.findByText('Rack server');
    expect(generateButton()).toBeDisabled();
  });

  it('marks both base-year dates as required for a service', () => {
    renderReview({ intake: { ...intakeFull, base_year_start: null, base_year_end: null } });
    expect(screen.getAllByText(/Required for a service/i)).toHaveLength(2);
  });

  it('shows gap marker on vendor_name when flagged', () => {
    renderReview({ gaps: ['vendor_name'] });
    expect(screen.getByText(/extraction didn't find this/i)).toBeInTheDocument();
  });

  it('asks for no NOAALink category and sends none', async () => {
    const onGenerate = vi.fn();
    renderReview({ onGenerate });
    expect(screen.queryByText(/NOAALink/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Type of requirement/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('checkbox', { name: /^(Software|Hardware|Services|Strategic Mgmt Services)$/ })).not.toBeInTheDocument();
    await waitFor(() => expect(generateButton()).toBeEnabled());
    await userEvent.click(generateButton());
    expect(onGenerate.mock.calls[0][0].intake).not.toHaveProperty('noaalink_categories');
  });

  it('"Edit in full wizard" link navigates to /new/:intakeId', () => {
    renderReview();
    const link = screen.getByRole('link', { name: /edit in full wizard/i });
    expect(link).toHaveAttribute('href', '/new/PR-1');
  });

  it('calls onGenerate with current form values, without estimated_value', async () => {
    const onGenerate = vi.fn();
    renderReview({ onGenerate });
    await waitFor(() => expect(generateButton()).toBeEnabled());
    await userEvent.click(generateButton());
    expect(onGenerate).toHaveBeenCalledOnce();
    const arg = onGenerate.mock.calls[0][0];
    expect(arg.intake.procurement_name).toBe('Widgets');
    expect(arg.intake).not.toHaveProperty('estimated_value');
    expect(arg.quote.vendor_name).toBe('Acme');
    expect(arg.intakeDirty).toBe(false);
    expect(arg.quoteDirty).toBe(false);
  });

  it('enables Generate after the user fills the base-year dates of a service', async () => {
    renderReview({ intake: { ...intakeFull, base_year_start: null, base_year_end: null } });
    await screen.findByText('Rack server');
    expect(generateButton()).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/base year start/i), '2026-06-01');
    await userEvent.type(screen.getByLabelText(/base year end/i), '2027-05-31');
    await waitFor(() => expect(generateButton()).toBeEnabled());
    expect(screen.queryByText(/Required for a service/i)).not.toBeInTheDocument();
  });

  it('marks intakeDirty when an intake field is edited', async () => {
    const onGenerate = vi.fn();
    renderReview({ onGenerate });
    const titleInput = screen.getByLabelText(/procurement title/i);
    await userEvent.clear(titleInput);
    await userEvent.type(titleInput, 'New Title');
    await waitFor(() => expect(generateButton()).toBeEnabled());
    await userEvent.click(generateButton());
    expect(onGenerate.mock.calls[0][0].intakeDirty).toBe(true);
  });

  it('shows a reminder to save quote edits before generating', async () => {
    renderReview();
    expect(await screen.findByText(/click "save" in the quote card/i)).toBeInTheDocument();
  });

  const QUOTE_RESP = { quote_id: 'q1', status: 'completed', extracted_data: quoteFull };
  const quoteQ1 = http.get(`${API}/quotes/q1`, () => HttpResponse.json(QUOTE_RESP));

  it('enables Generate for an opted-out intake without a priced estimate', async () => {
    server.use(quoteQ1);
    renderReview({ intake: { ...intakeFull, price_basis: 'vendor_quote' } }, unreadyEstimate);
    expect(await screen.findByRole('region', { name: /priced from the vendor quote/i })).toBeInTheDocument();
    await waitFor(() => expect(generateButton()).toBeEnabled());
    expect(screen.getByText(/priced from the vendor quote/i, { selector: 'span' })).toBeInTheDocument();
  });

  it('shows the quote total as the estimated value when opted out', async () => {
    server.use(quoteQ1);
    renderReview({ intake: { ...intakeFull, price_basis: 'vendor_quote' } }, unreadyEstimate);
    await screen.findByRole('region', { name: /priced from the vendor quote/i });
    expect(screen.getByLabelText(/estimated value/i)).toHaveValue('$45,000.00');
  });

  it('does not send the price basis with the review form', async () => {
    const onGenerate = vi.fn();
    server.use(quoteQ1);
    renderReview({ intake: { ...intakeFull, price_basis: 'vendor_quote' }, onGenerate }, unreadyEstimate);
    await waitFor(() => expect(generateButton()).toBeEnabled());
    await userEvent.setup().click(generateButton());
    await waitFor(() => expect(onGenerate).toHaveBeenCalled());
    expect(onGenerate.mock.calls[0][0].intake).not.toHaveProperty('price_basis');
  });

  it('shows the saved quote edit in the summary as well as the estimated value', async () => {
    server.use(quoteQ1);
    renderReview({ intake: { ...intakeFull, price_basis: 'vendor_quote' } }, unreadyEstimate);
    const region = await screen.findByRole('region', { name: /priced from the vendor quote/i });
    const user = userEvent.setup();
    const total = screen.getByLabelText(/total amount/i);
    await user.clear(total);
    await user.type(total, '50000');
    await user.click(screen.getByRole('button', { name: /^save$/i }));
    await waitFor(() => expect(screen.getByLabelText(/estimated value/i)).toHaveValue('$50,000.00'));
    expect(region).toHaveTextContent('$50,000.00');
  });

  it('says the quote has no prices when an opted-out quote loses them', async () => {
    server.use(quoteQ1);
    renderReview({
      intake: { ...intakeFull, price_basis: 'vendor_quote' },
      quote: { ...quoteFull, total_amount: null, line_items: [] },
    }, unreadyEstimate);
    await screen.findByRole('region', { name: /priced from the vendor quote/i });
    expect(generateButton()).toBeDisabled();
    // Once in the summary, once in the Generate footer.
    expect(screen.getAllByText(/the quote has no prices to price from/i)).toHaveLength(2);
  });

  it('keeps Generate disabled while a switch back to an independent estimate is in flight', async () => {
    server.use(
      quoteQ1,
      http.put(`${API}/intake/PR-1`, async () => {
        await delay(300);
        return HttpResponse.json({
          id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'Widgets', status: 'draft',
          data: { ...intakeFull, price_basis: 'independent_estimate' },
          created_at: '2026-01-01', updated_at: '2026-01-01',
        });
      }),
    );
    renderReview({ intake: { ...intakeFull, price_basis: 'vendor_quote' } }, unreadyEstimate);
    await waitFor(() => expect(generateButton()).toBeEnabled());

    await userEvent.setup().click(screen.getByRole('button', { name: /use an independent estimate instead/i }));

    await waitFor(() => expect(generateButton()).toBeDisabled());
    // The prop is static here, so once the PUT lands the screen is opted out again.
    await waitFor(() => expect(generateButton()).toBeEnabled());
  });

  it('keeps Generate disabled for an unpriced estimate that is not opted out', async () => {
    server.use(quoteQ1);
    renderReview({}, unreadyEstimate);
    await screen.findByText('Rack server');
    expect(generateButton()).toBeDisabled();
    expect(screen.getByRole('button', { name: /skip the independent estimate/i })).toBeInTheDocument();
  });

  it('shows the kind with its suggestion reason and switches the date fields', async () => {
    const user = userEvent.setup();
    renderReview();
    expect(screen.getByLabelText(/Requirement kind/i)).toHaveValue('service');
    expect(screen.getByText('Suggested from the quote.')).toBeInTheDocument();
    expect(screen.getByLabelText(/Base year start/i)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(/Requirement kind/i), 'supply');
    expect(screen.queryByLabelText(/Base year start/i)).not.toBeInTheDocument();
    expect(screen.getByLabelText(/Delivery date/i)).toBeInTheDocument();
    expect(screen.queryByText('Suggested from the quote.')).not.toBeInTheDocument();
  });

  it('drops the service-only fields and asks for a delivery date after a switch to supply', async () => {
    const user = userEvent.setup();
    renderReview({ intake: { ...intakeFull, delivery_schedule: null } });
    await waitFor(() => expect(generateButton()).toBeEnabled());
    expect(screen.getByLabelText(/no period of performance/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/option years/i)).toBeInTheDocument();
    expect(screen.queryByText(/Required for a supply/i)).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText(/Requirement kind/i), 'supply');

    expect(screen.queryByLabelText(/no period of performance/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/option years/i)).not.toBeInTheDocument();
    expect(screen.getByText(/Required for a supply/i)).toBeInTheDocument();
    expect(generateButton()).toBeDisabled();
  });

  it('a supply without a delivery date blocks Generate', async () => {
    renderReview({ intake: { ...intakeFull, requirement_kind: 'supply', delivery_schedule: null } });
    await screen.findByText('Rack server');
    expect(generateButton()).toBeDisabled();
    expect(screen.getByText(/Required for a supply/i)).toBeInTheDocument();
  });

  it('a supply needs only its delivery date, not base-year dates', async () => {
    renderReview({ intake: { ...intakeFull, requirement_kind: 'supply', base_year_start: null, base_year_end: null } });
    await waitFor(() => expect(generateButton()).toBeEnabled());
    expect(screen.queryByText(/Required for a/i)).not.toBeInTheDocument();
  });

  it('a service with no period of performance needs no dates', async () => {
    renderReview({ intake: {
      ...intakeFull, no_period_of_performance: true, base_year_start: null, base_year_end: null, delivery_schedule: null,
    } });
    await waitFor(() => expect(generateButton()).toBeEnabled());
    expect(screen.queryByText(/Required for a/i)).not.toBeInTheDocument();
  });

  it('blocks Generate after a switch from supply to a service without dates', async () => {
    const user = userEvent.setup();
    renderReview({ intake: { ...intakeFull, requirement_kind: 'supply', base_year_start: null, base_year_end: null } });
    await waitFor(() => expect(generateButton()).toBeEnabled());

    await user.selectOptions(screen.getByLabelText(/Requirement kind/i), 'service');

    expect(screen.getAllByText(/Required for a service/i)).toHaveLength(2);
    expect(generateButton()).toBeDisabled();
  });

  it('marks the dates the kind requires', async () => {
    const user = userEvent.setup();
    renderReview();
    const label = (name: string) => screen.getByText(name, { selector: 'label' });
    expect(label('Base year start')).toHaveTextContent('*');
    expect(label('Base year end')).toHaveTextContent('*');
    expect(label('Delivery date')).not.toHaveTextContent('*');

    await user.click(screen.getByLabelText(/no period of performance/i));
    expect(label('Base year start')).not.toHaveTextContent('*');
    expect(label('Base year end')).not.toHaveTextContent('*');

    await user.selectOptions(screen.getByLabelText(/Requirement kind/i), 'supply');
    expect(label('Delivery date')).toHaveTextContent('*');
  });

  it('sends the suggestion reason untouched when the kind was not changed', async () => {
    const onGenerate = vi.fn();
    renderReview({ onGenerate });
    await waitFor(() => expect(generateButton()).toBeEnabled());
    await userEvent.click(generateButton());
    expect(onGenerate.mock.calls[0][0].intake).toMatchObject({
      requirement_kind: 'service', requirement_kind_reason: 'Suggested from the quote.',
    });
  });

  it('sends a null reason once the person has changed the kind', async () => {
    const user = userEvent.setup();
    const onGenerate = vi.fn();
    renderReview({ onGenerate });
    await waitFor(() => expect(generateButton()).toBeEnabled());
    await user.selectOptions(screen.getByLabelText(/Requirement kind/i), 'supply');
    await waitFor(() => expect(generateButton()).toBeEnabled());
    await user.click(generateButton());
    expect(onGenerate.mock.calls[0][0].intake).toMatchObject({
      requirement_kind: 'supply', requirement_kind_reason: null,
    });
  });

  it('does not send the override ticked for a service once the kind is a supply', async () => {
    const user = userEvent.setup();
    const onGenerate = vi.fn();
    renderReview({ onGenerate });
    await waitFor(() => expect(generateButton()).toBeEnabled());
    await user.click(screen.getByLabelText(/no period of performance/i));
    await user.selectOptions(screen.getByLabelText(/Requirement kind/i), 'supply');
    await waitFor(() => expect(generateButton()).toBeEnabled());
    await user.click(generateButton());
    expect(onGenerate.mock.calls[0][0].intake).toMatchObject({
      requirement_kind: 'supply', no_period_of_performance: false,
    });
  });

  it('sends the override ticked for a service', async () => {
    const user = userEvent.setup();
    const onGenerate = vi.fn();
    renderReview({ onGenerate });
    await waitFor(() => expect(generateButton()).toBeEnabled());
    await user.click(screen.getByLabelText(/no period of performance/i));
    await user.click(generateButton());
    expect(onGenerate.mock.calls[0][0].intake).toMatchObject({
      requirement_kind: 'service', no_period_of_performance: true,
    });
  });

  it('the IT question is required and sent with the intake', async () => {
    const user = userEvent.setup();
    const onGenerate = vi.fn();
    renderReview({ intake: { ...intakeFull, is_it_purchase: null }, onGenerate });
    await screen.findByText('Rack server');
    expect(generateButton()).toBeDisabled();
    expect(screen.getByText(/confirm whether this is an IT purchase/i)).toBeInTheDocument();
    await user.click(screen.getByLabelText(/^Yes$/i, { selector: '#rev-it-yes' }));
    await waitFor(() => expect(generateButton()).toBeEnabled());
    await user.click(generateButton());
    expect(onGenerate.mock.calls[0][0].intake.is_it_purchase).toBe(true);
  });

  it('"No" answers the IT question too', async () => {
    const user = userEvent.setup();
    const onGenerate = vi.fn();
    renderReview({ intake: { ...intakeFull, is_it_purchase: null }, onGenerate });
    await screen.findByText('Rack server');
    await user.click(screen.getByLabelText(/^No$/i, { selector: '#rev-it-no' }));
    await waitFor(() => expect(generateButton()).toBeEnabled());
    expect(screen.queryByText(/confirm whether this is an IT purchase/i)).not.toBeInTheDocument();
    await user.click(generateButton());
    expect(onGenerate.mock.calls[0][0].intake.is_it_purchase).toBe(false);
  });

  it('groups the IT answers under their question and ties the error to the group', async () => {
    const user = userEvent.setup();
    renderReview({ intake: { ...intakeFull, is_it_purchase: null } });
    const question = screen.getByRole('radiogroup', { name: 'IT purchase?' });
    expect(question).toBeRequired();
    expect(within(question).getAllByRole('radio')).toHaveLength(2);
    expect(question).toHaveAccessibleDescription(/confirm whether this is an IT purchase/i);

    // The question itself is not a label for "Yes".
    await user.click(screen.getByText('IT purchase?'));
    expect(document.getElementById('rev-it-yes')).not.toBeChecked();

    await user.click(document.getElementById('rev-it-no') as HTMLInputElement);
    expect(question).toHaveAccessibleDescription('');
  });

  it('previews the checklist above Generate', async () => {
    server.use(http.get(`${API}/intake/PR-1/checklist`, () => HttpResponse.json({ entries: [
      { key: 'igce', title: 'IGCE', source: 'generated', applies: true, status: 'will_generate' },
      { key: 'sole_source', title: 'Sole source justification', source: 'generated', applies: false,
        status: 'not_applicable', reason: 'Not a sole-source procurement' },
    ] })));
    renderReview();
    expect(await screen.findByText('IGCE')).toBeInTheDocument();
    expect(previewGroup('Will be generated').getByText('IGCE')).toBeInTheDocument();
    expect(previewGroup('Not applicable').getByText(/Sole source justification/)).toBeInTheDocument();
  });
});

describe('QuickStartReview — stored dates a date input cannot show', () => {
  it('asks a supply for a delivery date when the stored one is free text', async () => {
    const onGenerate = vi.fn();
    renderReview({
      intake: { ...intakeFull, requirement_kind: 'supply', delivery_schedule: '30 days ARO' },
      onGenerate,
    });
    await screen.findByText('Rack server');
    expect(screen.getByLabelText(/delivery date/i)).toHaveValue('');
    expect(screen.getByText('Required for a supply')).toBeInTheDocument();
    // What was there before stays in view while the field is asked for.
    expect(screen.getByText('Previously entered: 30 days ARO')).toBeInTheDocument();
    expect(generateButton()).toBeDisabled();

    await userEvent.type(screen.getByLabelText(/delivery date/i), '2026-07-15');

    await waitFor(() => expect(generateButton()).toBeEnabled());
    expect(screen.queryByText('Required for a supply')).not.toBeInTheDocument();
    await userEvent.click(generateButton());
    expect(onGenerate.mock.calls[0][0].intake.delivery_schedule).toBe('2026-07-15');
  });

  it('asks a service for a start date when the stored one cannot be read', async () => {
    const onGenerate = vi.fn();
    renderReview({ intake: { ...intakeFull, base_year_start: 'Upon award' }, onGenerate });
    await screen.findByText('Rack server');
    expect(screen.getByLabelText(/base year start/i)).toHaveValue('');
    expect(screen.getAllByText('Required for a service')).toHaveLength(1);
    expect(screen.getByText('Previously entered: Upon award')).toBeInTheDocument();
    expect(generateButton()).toBeDisabled();

    await userEvent.type(screen.getByLabelText(/base year start/i), '2026-06-01');

    await waitFor(() => expect(generateButton()).toBeEnabled());
    await userEvent.click(generateButton());
    expect(onGenerate.mock.calls[0][0].intake.base_year_start).toBe('2026-06-01');
  });

  it('asks a service for an end date when the stored one cannot be read', async () => {
    renderReview({ intake: { ...intakeFull, base_year_end: '12 months after award' } });
    await screen.findByText('Rack server');
    expect(screen.getByLabelText(/base year end/i)).toHaveValue('');
    expect(screen.getByText('Previously entered: 12 months after award')).toBeInTheDocument();
    expect(generateButton()).toBeDisabled();
  });

  it('never sends the text it could not show', async () => {
    const onGenerate = vi.fn();
    // A service does not need a delivery date, so Generate is not held for it.
    renderReview({ intake: { ...intakeFull, delivery_schedule: '30 days ARO' }, onGenerate });
    await waitFor(() => expect(generateButton()).toBeEnabled());
    expect(screen.getByText('Previously entered: 30 days ARO')).toBeInTheDocument();
    await userEvent.click(generateButton());
    expect(onGenerate.mock.calls[0][0].intake.delivery_schedule).toBe('');
  });

  it('shows a stored numeric date as a date', async () => {
    renderReview({ intake: { ...intakeFull, requirement_kind: 'supply', delivery_schedule: '07/01/2026' } });
    await waitFor(() => expect(generateButton()).toBeEnabled());
    expect(screen.getByLabelText(/delivery date/i)).toHaveValue('2026-07-01');
    expect(screen.queryByText(/Previously entered/)).not.toBeInTheDocument();
  });

  it('says nothing about earlier entries when the stored dates are dates', () => {
    renderReview();
    expect(screen.queryByText(/Previously entered/)).not.toBeInTheDocument();
  });
});

describe('QuickStartReview — answers the checklist depends on', () => {
  it('saves the IT answer at once and previews the checklist again', async () => {
    const user = userEvent.setup();
    const backend = checklistBackend({ ...intakeFull, is_it_purchase: null });
    server.use(...backend.handlers);
    renderReview({ intake: backend.data });
    expect(await screen.findByText(/Section 508 determination/)).toBeInTheDocument();
    expect(previewGroup('Not applicable').getByText(/Section 508 determination/)).toBeInTheDocument();

    await user.click(document.getElementById('rev-it-yes') as HTMLInputElement);

    await waitFor(() => expect(previewGroup('Will be generated').getByText('Section 508 determination')).toBeInTheDocument());
    expect(backend.puts).toEqual([{ is_it_purchase: true }]);
    expect(backend.checklistCalls).toBe(2);
  });

  it('holds Generate while the IT answer is being saved', async () => {
    const user = userEvent.setup();
    const backend = checklistBackend({ ...intakeFull, is_it_purchase: null });
    let release: () => void = () => {};
    backend.hold = new Promise<void>((resolve) => { release = resolve; });
    server.use(...backend.handlers);
    renderReview({ intake: backend.data });
    await screen.findByText('Rack server');

    await user.click(document.getElementById('rev-it-yes') as HTMLInputElement);

    await waitFor(() => expect(backend.puts).toHaveLength(1));
    // Nothing is left to answer; only the save in flight holds Generate.
    expect(screen.queryByText(/confirm whether this is an IT purchase/i)).not.toBeInTheDocument();
    expect(generateButton()).toBeDisabled();

    release();
    await waitFor(() => expect(generateButton()).toBeEnabled());
  });

  it('saves the sole-source answer at once', async () => {
    const user = userEvent.setup();
    const backend = checklistBackend(intakeFull);
    server.use(...backend.handlers);
    renderReview();
    await screen.findByText(/Sole source justification/);

    await user.click(document.getElementById('rev-ss-yes') as HTMLInputElement);

    await waitFor(() => expect(previewGroup('Will be generated').getByText('Sole source justification')).toBeInTheDocument());
    await user.click(document.getElementById('rev-ss-no') as HTMLInputElement);
    await waitFor(() => expect(backend.puts).toEqual([{ is_sole_source: true }, { is_sole_source: false }]));
  });

  it('saves a change of kind at once, as the person\'s own choice', async () => {
    const user = userEvent.setup();
    const backend = checklistBackend(intakeFull);
    server.use(...backend.handlers);
    renderReview();
    await screen.findByText(/Sole source justification/);

    await user.selectOptions(screen.getByLabelText(/Requirement kind/i), 'supply');

    await waitFor(() => expect(backend.puts).toEqual([{ requirement_kind: 'supply', requirement_kind_reason: null }]));
    await waitFor(() => expect(backend.checklistCalls).toBe(2));
  });

  const answerControls = () => [
    document.getElementById('rev-it-yes'), document.getElementById('rev-it-no'),
    document.getElementById('rev-ss-yes'), document.getElementById('rev-ss-no'),
    screen.getByLabelText(/Requirement kind/i),
  ] as HTMLElement[];

  it('leaves the answers alone while the package is being generated', async () => {
    const backend = checklistBackend(intakeFull);
    server.use(...backend.handlers);
    renderReview({ isGenerating: true });
    await screen.findByText(/Sole source justification/);
    for (const control of answerControls()) expect(control).toBeDisabled();

    // Even a change that got past the disabled control saves nothing.
    fireEvent.change(screen.getByLabelText(/Requirement kind/i), { target: { value: 'supply' } });
    fireEvent.click(document.getElementById('rev-it-no') as HTMLInputElement);
    fireEvent.click(document.getElementById('rev-ss-yes') as HTMLInputElement);
    await delay(50);
    expect(backend.puts).toEqual([]);
    expect(screen.getByText('Suggested from the quote.')).toBeInTheDocument();
    expect(document.getElementById('rev-it-yes')).toBeChecked();
    expect(document.getElementById('rev-ss-no')).toBeChecked();
  });

  it('gives the answers back, with their values, when generating ends without leaving', async () => {
    const onGenerate = vi.fn();
    const review = (isGenerating: boolean) => (
      <QuickStartReview intakeId="PR-1" quoteId="q1" intake={intakeFull} quote={quoteFull} gaps={[]}
        onGenerate={onGenerate} isGenerating={isGenerating} />
    );
    server.use(http.get(`${API}/estimates/PR-1`, () => HttpResponse.json(readyEstimate)));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { rerender } = render(review(false), {
      wrapper: ({ children }) => <QueryClientProvider client={qc}><MemoryRouter>{children}</MemoryRouter></QueryClientProvider>,
    });
    await waitFor(() => expect(generateButton()).toBeEnabled());
    for (const control of answerControls()) expect(control).toBeEnabled();

    rerender(review(true));
    for (const control of answerControls()) expect(control).toBeDisabled();
    rerender(review(false));
    for (const control of answerControls()) expect(control).toBeEnabled();

    await userEvent.click(generateButton());
    expect(onGenerate.mock.calls[0][0].intake).toMatchObject({
      requirement_kind: 'service', requirement_kind_reason: 'Suggested from the quote.',
      is_it_purchase: true, is_sole_source: false,
    });
  });

  it('still hands the whole form to Generate after an answer was saved on its own', async () => {
    const user = userEvent.setup();
    const onGenerate = vi.fn();
    const backend = checklistBackend({ ...intakeFull, is_it_purchase: null });
    server.use(...backend.handlers);
    renderReview({ intake: backend.data, onGenerate });
    await screen.findByText('Rack server');

    await user.click(document.getElementById('rev-it-yes') as HTMLInputElement);
    await waitFor(() => expect(generateButton()).toBeEnabled());
    await user.click(generateButton());

    expect(onGenerate.mock.calls[0][0].intake).toMatchObject({
      procurement_name: 'Widgets', requirement_kind: 'service', is_it_purchase: true, is_sole_source: false,
    });
  });
});

describe('QuickStartReview — while prices are being researched', () => {
  const researching = makeEstimate({ lines: [makeLine({ research_status: 'running' })] });

  it('says so in the intro and beside Generate instead of asking the user to price the estimate', async () => {
    renderReview({}, researching);

    expect(await screen.findByText(/prices are being researched now/i)).toBeInTheDocument();
    expect(screen.getByText('Prices are still being researched.')).toBeInTheDocument();
    expect(screen.queryByText(/price the estimate from independent sources/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/finish the cost estimate to enable generate/i)).not.toBeInTheDocument();
    expect(generateButton()).toBeDisabled();
  });

  it('goes back to the usual wording when research ends with a line unpriced', async () => {
    renderReview({}, researching);
    await screen.findByText(/prices are being researched now/i);

    setEstimate(makeEstimate({
      revision: 2,
      lines: [makeLine({ research_status: 'done', research_note: 'No independent pricing found' })],
    }));

    expect(await screen.findByText(/finish the cost estimate to enable generate/i)).toBeInTheDocument();
    expect(screen.getByText(/price the estimate from independent sources/i)).toBeInTheDocument();
    expect(screen.queryByText(/prices are being researched now/i)).not.toBeInTheDocument();
  });
});

describe('QuickStartReview — ITIA auto-fill', () => {
  // Threshold and default number come from the msw SAMPLE_DEFAULTS.itia (150_000).
  it('fills the default ITIA number when the estimate total is at or below the threshold', async () => {
    renderReview();
    await waitFor(() => expect(screen.getByLabelText(/itia number/i)).toHaveValue('ITIA-0-26-0001'));
  });

  it('leaves ITIA empty when the estimate total is above the threshold', async () => {
    const big = makeEstimate({
      lines: [makePricedLine({ selected_unit_price: 100_000, extended_price: 200_000 })],
    });
    renderReview({}, big);
    await waitFor(() => expect(screen.getByLabelText(/estimated value/i)).toHaveValue('$200,000.00'));
    expect(screen.getByLabelText(/itia number/i)).toHaveValue('');
  });

  it('leaves ITIA empty while the estimate is not ready', async () => {
    renderReview({}, unreadyEstimate);
    await screen.findByText('Rack server');
    expect(screen.getByLabelText(/itia number/i)).toHaveValue('');
  });

  it('does not overwrite an ITIA number the intake already has', async () => {
    renderReview({ intake: { ...intakeFull, itia_number: 'ITIA-9-26-0042' } });
    await waitFor(() => expect(generateButton()).toBeEnabled());
    expect(screen.getByLabelText(/itia number/i)).toHaveValue('ITIA-9-26-0042');
  });

  it('does not overwrite an ITIA number the user typed when the total changes', async () => {
    renderReview({}, unreadyEstimate);
    await screen.findByText('Rack server');
    await userEvent.type(screen.getByLabelText(/itia number/i), 'ITIA-MINE');

    // The estimate becomes ready under the threshold; an untouched field would
    // now be filled with the default.
    setEstimate(readyEstimate);
    await waitFor(() => expect(screen.getByLabelText(/estimated value/i)).toHaveValue('$200.00'));
    expect(screen.getByLabelText(/itia number/i)).toHaveValue('ITIA-MINE');
  });

  it('follows the total as it changes: default below the threshold, empty above it', async () => {
    renderReview({}, unreadyEstimate);
    await screen.findByText('Rack server');
    expect(screen.getByLabelText(/itia number/i)).toHaveValue('');

    setEstimate(readyEstimate);
    await waitFor(() => expect(screen.getByLabelText(/itia number/i)).toHaveValue('ITIA-0-26-0001'));

    setEstimate(makeEstimate({
      lines: [makePricedLine({ selected_unit_price: 100_000, extended_price: 200_000 })],
    }));
    await waitFor(() => expect(screen.getByLabelText(/estimated value/i)).toHaveValue('$200,000.00'));
    expect(screen.getByLabelText(/itia number/i)).toHaveValue('');
  });
});

describe('QuickStartReview sourcing', () => {
  it('shows the sourcing section in compact form', async () => {
    renderReview();
    expect(await screen.findByText('Sourcing (FAR Part 8)')).toBeInTheDocument();
  });

  it('reads the live intake, so codes saved in the background show up', async () => {
    server.use(http.get(`${API}/intake/PR-1`, () =>
      HttpResponse.json(intakeResponse({ ...intakeFull, psc_code: '7025', checked_agency_inventory: true }))));
    renderReview();
    await screen.findByLabelText('I checked agency inventory');
    await waitFor(() => expect(screen.getByLabelText('I checked agency inventory')).toBeChecked());
  });
});
