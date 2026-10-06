import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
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
    expect(screen.getByLabelText(/Requirement kind/i)).toBeInTheDocument();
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
    await user.type(screen.getByLabelText(/Delivery date/i), '2026-07-01');
    await user.click(screen.getByRole('button', { name: /Next/i }));

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({
      requisition_number: 'PR-001',
      procurement_name: 'Cloud storage',
      contract_type: 'FFP',
      requirement_kind: 'supply',
      requirement_kind_reason: 'No service period or service terms found.',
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
          requirement_kind: 'service',
        }}
      />,
    );
    expect(screen.getByLabelText(/Requisition number/i)).toHaveValue('PR-9');
    expect(screen.getByLabelText(/Procurement name/i)).toHaveValue('Existing');
  });

  it('suggests Service from the title and shows the reason', async () => {
    const user = userEvent.setup();
    renderForm(<IntakeForm onSubmit={vi.fn()} />);
    await user.type(screen.getByLabelText(/Procurement name/i), 'Backup software subscription');
    expect(screen.getByLabelText(/Requirement kind/i)).toHaveValue('service');
    expect(screen.getByText("Found 'subscription' in the title.")).toBeInTheDocument();
  });

  it('a kind the person picks sticks and clears the reason', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} />);
    await user.type(screen.getByLabelText(/Requisition number/i), 'PR-1');
    await user.selectOptions(screen.getByLabelText(/Requirement kind/i), 'service');
    await user.type(screen.getByLabelText(/Procurement name/i), 'Rack servers');
    expect(screen.getByLabelText(/Requirement kind/i)).toHaveValue('service');
    expect(screen.queryByText(/No service period/)).not.toBeInTheDocument();
    await user.type(screen.getByLabelText(/Base year start/i), '2026-06-01');
    await user.type(screen.getByLabelText(/Base year end/i), '2027-05-31');
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ requirement_kind: 'service', requirement_kind_reason: null });
  });

  it('a supply asks for a delivery date and hides the period fields', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} />);
    await user.type(screen.getByLabelText(/Requisition number/i), 'PR-1');
    await user.type(screen.getByLabelText(/Procurement name/i), 'Rack servers');
    expect(screen.queryByLabelText(/Base year start/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/No Period of Performance/i)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Next/i }));
    expect(await screen.findByText(/Delivery date is required for a supply/i)).toBeInTheDocument();
    expect(submit).not.toHaveBeenCalled();
    await user.type(screen.getByLabelText(/Delivery date/i), '2026-07-01');
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ requirement_kind: 'supply', delivery_schedule: '2026-07-01' });
  });

  it('a service needs both base-year dates unless the override is on', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={{ requirement_kind: 'service', requirement_kind_reason: null }} />);
    await user.type(screen.getByLabelText(/Requisition number/i), 'PR-1');
    await user.type(screen.getByLabelText(/Procurement name/i), 'Janitorial');
    await user.click(screen.getByRole('button', { name: /Next/i }));
    expect(await screen.findAllByText(/Required for a service/i)).toHaveLength(2);
    await user.click(screen.getByLabelText(/No Period of Performance/i));
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
  });

  it('shows a stored suggestion reason for an existing intake without re-suggesting', () => {
    renderForm(<IntakeForm onSubmit={vi.fn()} initial={{
      requisition_number: 'PR-9', procurement_name: 'Rack servers',
      requirement_kind: 'service', requirement_kind_reason: 'Suggested from the quote.',
    }} />);
    expect(screen.getByLabelText(/Requirement kind/i)).toHaveValue('service');
    expect(screen.getByText('Suggested from the quote.')).toBeInTheDocument();
  });
});
