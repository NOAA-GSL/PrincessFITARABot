import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { ComplianceForm } from '@/components/wizard/ComplianceForm';

function renderForm(ui: React.ReactElement) {
  return render(<MemoryRouter>{ui}</MemoryRouter>);
}

describe('ComplianceForm', () => {
  it('renders compliance toggles', () => {
    renderForm(<ComplianceForm onSubmit={vi.fn()} onBack={vi.fn()} />);
    expect(screen.getByLabelText(/IT purchase/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Section 508 applicable/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^Sole source$/i)).toBeInTheDocument();
  });

  it('reveals ICT item name when 508 is checked', async () => {
    const user = userEvent.setup();
    renderForm(<ComplianceForm onSubmit={vi.fn()} onBack={vi.fn()} />);
    expect(screen.queryByLabelText(/ICT item name/i)).not.toBeInTheDocument();
    await user.click(screen.getByLabelText(/Section 508 applicable/i));
    expect(screen.getByLabelText(/ICT item name/i)).toBeInTheDocument();
  });

  it('reveals sole source rationale fields when sole source is checked', async () => {
    const user = userEvent.setup();
    renderForm(<ComplianceForm onSubmit={vi.fn()} onBack={vi.fn()} />);
    expect(screen.queryByLabelText(/Sole source rationale type/i)).not.toBeInTheDocument();
    await user.click(screen.getByLabelText(/^Sole source$/i));
    expect(screen.getByLabelText(/Sole source rationale type/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^Sole source rationale$/i)).toBeInTheDocument();
  });
});
