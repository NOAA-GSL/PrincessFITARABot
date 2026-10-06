import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { server } from '../../mocks/server';
import { GenerateStep } from '@/components/wizard/GenerateStep';

const API = '*/api';

function renderStep(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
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

  it('calls onGenerate with the PDF flag only', async () => {
    const onGenerate = vi.fn();
    const user = userEvent.setup();
    renderStep(<GenerateStep intakeId="PR-1" intake={intake} onBack={vi.fn()} onGenerate={onGenerate} />);
    await user.click(screen.getByLabelText(/Convert to PDF/i));
    await user.click(screen.getByRole('button', { name: /Generate/i }));
    expect(onGenerate).toHaveBeenCalledWith({ convert_to_pdf: false });
  });
});
