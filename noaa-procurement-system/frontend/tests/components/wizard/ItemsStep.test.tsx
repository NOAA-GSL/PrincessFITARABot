import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../../mocks/server';
import { ItemsStep } from '@/components/wizard/ItemsStep';

const API = '*/api';

function renderStep(props: Partial<React.ComponentProps<typeof ItemsStep>> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ItemsStep
          intakeId="PR-1"
          selectedQuoteId={null}
          hasEstimate={false}
          intake={{ requirement_kind: 'supply', requirement_kind_reason: null }}
          onQuoteSelected={vi.fn()}
          onEnterByHand={vi.fn()}
          onNext={vi.fn()}
          onBack={vi.fn()}
          {...props}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const noQuotes = http.get(`${API}/quotes`, () => HttpResponse.json({ quotes: [], total: 0 }));

const completedQuote = http.get(`${API}/quotes`, () =>
  HttpResponse.json({
    quotes: [{
      quote_id: 'q1', status: 'completed', filename: 'a.pdf',
      intake_id: 'PR-1', file_size: 100, uploaded_at: '2026-04-01T00:00:00',
      extracted_data: { vendor_name: 'X', currency: 'USD', line_items: [], confidence_score: 1 },
    }],
    total: 1,
  }),
);

describe('ItemsStep', () => {
  it('renders empty state when no quotes', async () => {
    server.use(noQuotes);
    renderStep();
    await waitFor(() => expect(screen.getByText(/Drag and drop/i)).toBeInTheDocument());
  });

  it('lists uploaded quotes and shows Analyze button', async () => {
    server.use(
      http.get(`${API}/quotes`, () =>
        HttpResponse.json({
          quotes: [{
            quote_id: 'q1', status: 'uploaded', filename: 'a.pdf',
            intake_id: 'PR-1', file_size: 100, uploaded_at: '2026-04-01T00:00:00',
          }],
          total: 1,
        }),
      ),
    );
    renderStep();
    await waitFor(() => expect(screen.getByText('a.pdf')).toBeInTheDocument());
    expect(screen.getByRole('button', { name: /Analyze/i })).toBeInTheDocument();
  });

  it('fires onQuoteSelected when "Use this quote" clicked', async () => {
    const onSelected = vi.fn();
    server.use(completedQuote);
    renderStep({ onQuoteSelected: onSelected });
    const user = userEvent.setup();
    await waitFor(() => expect(screen.getByText('a.pdf')).toBeInTheDocument());
    await user.click(screen.getByRole('button', { name: /Use this quote/i }));
    expect(onSelected).toHaveBeenCalledWith('q1');
  });

  it('lets a draft with a quote already chosen, but no estimate yet, use that quote', async () => {
    const onSelected = vi.fn();
    server.use(completedQuote);
    renderStep({ selectedQuoteId: 'q1', hasEstimate: false, onQuoteSelected: onSelected });
    await userEvent.click(await screen.findByRole('button', { name: /use this quote/i }));
    expect(onSelected).toHaveBeenCalledWith('q1');
  });

  it('shows the chosen quote as selected once the estimate exists', async () => {
    server.use(completedQuote);
    renderStep({ selectedQuoteId: 'q1', hasEstimate: true });
    expect(await screen.findByRole('button', { name: /^selected$/i })).toBeDisabled();
  });

  it('disables "Use this quote" while an earlier choice is still being saved', async () => {
    server.use(completedQuote);
    renderStep({ isSubmitting: true });
    expect(await screen.findByRole('button', { name: /use this quote/i })).toBeDisabled();
  });

  it('explains that quote prices are not used in the estimate', async () => {
    server.use(noQuotes);
    renderStep();
    expect(await screen.findByText(/quote prices are kept for reference only/i)).toBeInTheDocument();
  });

  it('fires onEnterByHand when "Enter items by hand" clicked', async () => {
    const onEnterByHand = vi.fn();
    server.use(noQuotes);
    renderStep({ onEnterByHand });
    await userEvent.click(screen.getByRole('button', { name: /enter items by hand/i }));
    expect(onEnterByHand).toHaveBeenCalledOnce();
  });

  it('disables Next until the intake has an estimate', async () => {
    server.use(noQuotes);
    renderStep({ hasEstimate: false });
    expect(screen.getByRole('button', { name: /^next$/i })).toBeDisabled();
  });

  it('enables Next and fires onNext once an estimate exists', async () => {
    const onNext = vi.fn();
    server.use(noQuotes);
    renderStep({ hasEstimate: true, onNext });
    await userEvent.click(screen.getByRole('button', { name: /^next$/i }));
    expect(onNext).toHaveBeenCalledOnce();
  });

  const quotesHandler = (...quotes: Array<{ quote_id: string; extracted_data: Record<string, unknown> }>) =>
    http.get(`${API}/quotes`, () =>
      HttpResponse.json({
        quotes: quotes.map((q) => ({
          status: 'completed', filename: `${q.quote_id}.pdf`, intake_id: 'PR-1', file_size: 100,
          uploaded_at: '2026-04-01T00:00:00', ...q,
          extracted_data: { vendor_name: 'X', currency: 'USD', line_items: [], confidence_score: 1, ...q.extracted_data },
        })),
        total: quotes.length,
      }),
    );

  const serviceQuote = quotesHandler({
    quote_id: 'q1',
    extracted_data: { requirement_kind: 'service', requirement_kind_reason: 'Annual subscription.' },
  });

  it('warns when the analysed quote looks like the other kind', async () => {
    server.use(serviceQuote);
    renderStep({ intake: { requirement_kind: 'supply', requirement_kind_reason: null } });
    expect(await screen.findByRole('status')).toHaveTextContent('The quote looks like a service: Annual subscription. Change this on the Intake step.');
    expect(screen.getByRole('link', { name: /change this on the intake step/i })).toHaveAttribute('href', '/new/PR-1');
  });

  it('ends the reason with a full stop when the extraction left it off', async () => {
    server.use(quotesHandler({
      quote_id: 'q1',
      extracted_data: { requirement_kind: 'service', requirement_kind_reason: 'Annual subscription ' },
    }));
    renderStep();
    expect(await screen.findByRole('status')).toHaveTextContent('The quote looks like a service: Annual subscription. Change this on the Intake step.');
  });

  it('keeps the notice but drops its link while a step save is in flight', async () => {
    server.use(serviceQuote);
    renderStep({ isSubmitting: true });
    expect(await screen.findByRole('status')).toHaveTextContent('The quote looks like a service: Annual subscription.');
    expect(screen.queryByRole('link', { name: /change this on the intake step/i })).not.toBeInTheDocument();
  });

  it('warns when the kind was only suggested, too', async () => {
    server.use(serviceQuote);
    renderStep({ intake: { requirement_kind: 'supply', requirement_kind_reason: 'No service period or service terms found.' } });
    expect(await screen.findByRole('status')).toHaveTextContent('The quote looks like a service: Annual subscription. Change this on the Intake step.');
  });

  it('stays quiet when the chosen kind and the quote agree', async () => {
    server.use(serviceQuote);
    renderStep({ intake: { requirement_kind: 'service', requirement_kind_reason: null } });
    await screen.findByText('q1.pdf');
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('stays quiet when a suggested kind and the quote agree', async () => {
    server.use(serviceQuote);
    renderStep({ intake: { requirement_kind: 'service', requirement_kind_reason: "Found 'subscription' in the title." } });
    await screen.findByText('q1.pdf');
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('warns a chosen supply when the quote gives no kind but both period dates', async () => {
    server.use(quotesHandler({
      quote_id: 'q1', extracted_data: { period_start: '2026-10-01', period_end: '2027-09-30' },
    }));
    renderStep();
    expect(await screen.findByRole('status')).toHaveTextContent(
      'The quote looks like a service: The quote gives a service period 2026-10-01 to 2027-09-30.',
    );
  });

  it('warns a suggested supply when the quote gives both period dates', async () => {
    server.use(quotesHandler({
      quote_id: 'q1', extracted_data: { period_start: '2026-10-01', period_end: '2027-09-30' },
    }));
    renderStep({ intake: { requirement_kind: 'supply', requirement_kind_reason: 'No service period or service terms found.' } });
    expect(await screen.findByRole('status')).toHaveTextContent(
      'The quote looks like a service: The quote gives a service period 2026-10-01 to 2027-09-30.',
    );
  });

  it('stays quiet when the period fields hold text that is not a date', async () => {
    // A service word puts the suggestion at service, but only a kind or a real period counts here.
    server.use(quotesHandler({
      quote_id: 'q1',
      extracted_data: { period_start: 'N/A', period_end: 'N/A', product_description: 'Annual support' },
    }));
    renderStep();
    await screen.findByText('q1.pdf');
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('stays quiet when the only signal is a service word in a line item', async () => {
    server.use(quotesHandler({
      quote_id: 'q1',
      extracted_data: { line_items: [{ description: 'Annual support', quantity: 1, unit_price: 100, total: 100 }] },
    }));
    renderStep();
    await screen.findByText('q1.pdf');
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('goes by the selected quote when more than one is analysed', async () => {
    server.use(quotesHandler(
      { quote_id: 'q1', extracted_data: { requirement_kind: 'supply', requirement_kind_reason: 'Hardware only.' } },
      { quote_id: 'q2', extracted_data: { requirement_kind: 'service', requirement_kind_reason: 'Annual subscription.' } },
    ));
    renderStep({ selectedQuoteId: 'q2' });
    expect(await screen.findByRole('status')).toHaveTextContent('The quote looks like a service: Annual subscription.');
  });
});
