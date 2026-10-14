import { describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../../mocks/server';
import { GenerateStep } from '@/components/wizard/GenerateStep';

const API = '*/api';

// The client of the most recent render, for tests that change the cache.
let qc: QueryClient;

function renderStep(ui: React.ReactElement) {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><MemoryRouter>{ui}</MemoryRouter></QueryClientProvider>);
}

describe('GenerateStep', () => {
  const intake = {
    requisition_number: 'PR-1',
    procurement_name: 'Cloud storage',
    contract_type: 'FFP' as const,
    requirement_kind: 'service' as const,
    estimated_value: '5000',
  };

  it('renders the intake summary with the kind label', () => {
    renderStep(<GenerateStep intakeId="PR-1" intake={intake} onBack={vi.fn()} onGenerate={vi.fn()} />);
    expect(screen.getByText('PR-1')).toBeInTheDocument();
    expect(screen.getByText('FFP / Service')).toBeInTheDocument();
    expect(screen.queryByLabelText(/Include sole source/i)).not.toBeInTheDocument();
  });

  it('previews what the package will include', async () => {
    server.use(http.get(`${API}/intake/PR-1/checklist`, () => HttpResponse.json({ entries: [
      { key: 'igce', title: 'IGCE', source: 'generated', applies: true, status: 'will_generate' },
      { key: 'eo_14222', title: 'EO 14222 approval information', source: 'external', applies: true, status: 'needed' },
    ] })));
    renderStep(<GenerateStep intakeId="PR-1" intake={intake} onBack={vi.fn()} onGenerate={vi.fn()} />);
    expect(await screen.findByText('IGCE')).toBeInTheDocument();
    expect(screen.getByText('EO 14222 approval information')).toBeInTheDocument();
  });

  it('keeps a loaded list when a later refetch fails', async () => {
    server.use(http.get(`${API}/intake/PR-1/checklist`, () => HttpResponse.json({ entries: [
      { key: 'igce', title: 'IGCE', source: 'generated', applies: true, status: 'will_generate' },
    ] })));
    renderStep(<GenerateStep intakeId="PR-1" intake={intake} onBack={vi.fn()} onGenerate={vi.fn()} />);
    expect(await screen.findByText('IGCE')).toBeInTheDocument();

    server.use(http.get(`${API}/intake/PR-1/checklist`, () => new HttpResponse(null, { status: 500 })));
    await act(() => qc.invalidateQueries({ queryKey: ['intake', 'PR-1', 'checklist'] }));
    await waitFor(() => expect(qc.getQueryState(['intake', 'PR-1', 'checklist'])?.status).toBe('error'));

    expect(screen.getByText('IGCE')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('still generates when the checklist cannot be loaded', async () => {
    server.use(http.get(`${API}/intake/PR-1/checklist`, () => new HttpResponse(null, { status: 500 })));
    const onGenerate = vi.fn();
    renderStep(<GenerateStep intakeId="PR-1" intake={intake} onBack={vi.fn()} onGenerate={onGenerate} />);
    expect(await screen.findByRole('alert')).toHaveTextContent(/couldn't load the checklist/i);
    const generate = screen.getByRole('button', { name: /Generate/i });
    expect(generate).toBeEnabled();
    await userEvent.click(generate);
    expect(onGenerate).toHaveBeenCalledWith({ convert_to_pdf: true });
  });

  it('calls onGenerate with the PDF flag only', async () => {
    const onGenerate = vi.fn();
    const user = userEvent.setup();
    renderStep(<GenerateStep intakeId="PR-1" intake={intake} onBack={vi.fn()} onGenerate={onGenerate} />);
    await user.click(screen.getByLabelText(/Convert to PDF/i));
    await user.click(screen.getByRole('button', { name: /Generate/i }));
    expect(onGenerate).toHaveBeenCalledWith({ convert_to_pdf: false });
  });
});
