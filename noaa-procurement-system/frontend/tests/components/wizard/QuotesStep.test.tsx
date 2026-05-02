import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../../mocks/server';
import { QuotesStep } from '@/components/wizard/QuotesStep';

const API = '*/api';

function renderWithProviders(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('QuotesStep', () => {
  it('renders empty state when no quotes', async () => {
    server.use(
      http.get(`${API}/quotes`, () => HttpResponse.json({ quotes: [], total: 0 })),
    );
    renderWithProviders(<QuotesStep intakeId="PR-1" selectedQuoteId={null} onQuoteSelected={vi.fn()} onBack={vi.fn()} />);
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
    renderWithProviders(<QuotesStep intakeId="PR-1" selectedQuoteId={null} onQuoteSelected={vi.fn()} onBack={vi.fn()} />);
    await waitFor(() => expect(screen.getByText('a.pdf')).toBeInTheDocument());
    expect(screen.getByRole('button', { name: /Analyze/i })).toBeInTheDocument();
  });

  it('fires onQuoteSelected when "Use this quote" clicked', async () => {
    const onSelected = vi.fn();
    server.use(
      http.get(`${API}/quotes`, () =>
        HttpResponse.json({
          quotes: [{
            quote_id: 'q1', status: 'completed', filename: 'a.pdf',
            intake_id: 'PR-1', file_size: 100, uploaded_at: '2026-04-01T00:00:00',
            extracted_data: { vendor_name: 'X', currency: 'USD', line_items: [], confidence_score: 1 },
          }],
          total: 1,
        }),
      ),
    );
    renderWithProviders(<QuotesStep intakeId="PR-1" selectedQuoteId={null} onQuoteSelected={onSelected} onBack={vi.fn()} />);
    const user = userEvent.setup();
    await waitFor(() => expect(screen.getByText('a.pdf')).toBeInTheDocument());
    await user.click(screen.getByRole('button', { name: /Use this quote/i }));
    expect(onSelected).toHaveBeenCalledWith('q1');
  });
});
