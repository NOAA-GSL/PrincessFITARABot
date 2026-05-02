import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { IntakeForm } from '@/components/wizard/IntakeForm';

function renderForm(ui: React.ReactElement) {
  return render(<MemoryRouter>{ui}</MemoryRouter>);
}

describe('IntakeForm', () => {
  it('renders required fields', () => {
    renderForm(<IntakeForm onSubmit={vi.fn()} />);
    expect(screen.getByLabelText(/Requisition number/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Procurement name/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Contract type/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Requirement type/i)).toBeInTheDocument();
  });

  it('blocks submit until required fields are filled', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} />);
    await user.click(screen.getByRole('button', { name: /Next/i }));
    expect(submit).not.toHaveBeenCalled();
    expect(await screen.findAllByText(/required/i)).not.toHaveLength(0);
  });

  it('submits with the captured values', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} />);
    await user.type(screen.getByLabelText(/Requisition number/i), 'PR-001');
    await user.type(screen.getByLabelText(/Procurement name/i), 'Cloud storage');
    await user.click(screen.getByRole('button', { name: /Next/i }));

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({
      requisition_number: 'PR-001',
      procurement_name: 'Cloud storage',
      contract_type: 'FFP',
      requirement_type: 'IT',
    });
  });

  it('pre-fills from initial values when editing', () => {
    renderForm(
      <IntakeForm
        onSubmit={vi.fn()}
        initial={{
          requisition_number: 'PR-9',
          procurement_name: 'Existing',
          contract_type: 'CPFF',
          requirement_type: 'Services',
        }}
      />,
    );
    expect(screen.getByLabelText(/Requisition number/i)).toHaveValue('PR-9');
    expect(screen.getByLabelText(/Procurement name/i)).toHaveValue('Existing');
  });
});
