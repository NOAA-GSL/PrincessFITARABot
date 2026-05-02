import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { GenerateStep } from '@/components/wizard/GenerateStep';

function renderForm(ui: React.ReactElement) {
  return render(<MemoryRouter>{ui}</MemoryRouter>);
}

describe('GenerateStep', () => {
  const intake = {
    requisition_number: 'PR-1',
    procurement_name: 'Cloud storage',
    contract_type: 'FFP' as const,
    requirement_type: 'IT' as const,
    is_sole_source: false,
  };

  it('renders intake summary', () => {
    renderForm(<GenerateStep intake={intake} onBack={vi.fn()} onGenerate={vi.fn()} />);
    expect(screen.getByText('PR-1')).toBeInTheDocument();
    expect(screen.getByText('Cloud storage')).toBeInTheDocument();
  });

  it('defaults include_sole_source to intake.is_sole_source', async () => {
    renderForm(<GenerateStep intake={{ ...intake, is_sole_source: true }} onBack={vi.fn()} onGenerate={vi.fn()} />);
    const cb = screen.getByLabelText(/Include sole source/i) as HTMLInputElement;
    expect(cb.checked).toBe(true);
  });

  it('calls onGenerate with the chosen flags', async () => {
    const onGenerate = vi.fn();
    const user = userEvent.setup();
    renderForm(<GenerateStep intake={intake} onBack={vi.fn()} onGenerate={onGenerate} />);
    await user.click(screen.getByLabelText(/Convert to PDF/i)); // toggle off
    await user.click(screen.getByRole('button', { name: /Generate/i }));
    expect(onGenerate).toHaveBeenCalledWith({ include_sole_source: false, convert_to_pdf: false });
  });
});
