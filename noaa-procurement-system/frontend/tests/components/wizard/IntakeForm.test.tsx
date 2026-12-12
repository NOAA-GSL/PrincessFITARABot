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

  it('asks for no time constraint, and an intake stored with one neither shows nor sends it', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    // The NOAALink Worksheet alone printed it. A record saved while it was made carries the key.
    const stored = {
      requisition_number: 'PR-9',
      procurement_name: 'Existing',
      delivery_schedule: '2026-07-01',
      time_constraint: '2026-06-15',
    };
    renderForm(<IntakeForm onSubmit={submit} initial={stored} />);
    expect(screen.queryByLabelText(/Time constraint/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Time constraint/i)).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue('2026-06-15')).not.toBeInTheDocument();
    expect(screen.getByLabelText(/Delivery date/i)).toHaveValue('2026-07-01');
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ requisition_number: 'PR-9', delivery_schedule: '2026-07-01' });
    expect(submit.mock.calls[0][0]).not.toHaveProperty('time_constraint');
  });

  it('asks for no NOAALink category, and an intake stored with some neither shows nor sends them', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    // A record saved while the worksheet was made carries the key; the form's type no longer has it.
    const stored = {
      requisition_number: 'PR-9',
      procurement_name: 'Existing',
      delivery_schedule: '2026-07-01',
      noaalink_categories: ['Software', 'SMS'],
    };
    renderForm(<IntakeForm onSubmit={submit} initial={stored} />);
    expect(screen.queryByText(/NOAALink/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('checkbox', { name: /^(Software|Hardware|Services|Strategic Mgmt Services)$/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ requisition_number: 'PR-9', procurement_name: 'Existing' });
    expect(submit.mock.calls[0][0]).not.toHaveProperty('noaalink_categories');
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
    expect(screen.getByLabelText(/Contract type/i)).toHaveValue('CPFF');
    expect(screen.getByLabelText(/Requirement kind/i)).toHaveValue('service');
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

  it('shows a stored suggestion reason for an existing intake without re-suggesting', async () => {
    const user = userEvent.setup();
    renderForm(<IntakeForm onSubmit={vi.fn()} initial={{
      requisition_number: 'PR-9', procurement_name: 'Rack servers',
      requirement_kind: 'service', requirement_kind_reason: 'Suggested from the quote.',
    }} />);
    expect(screen.getByLabelText(/Requirement kind/i)).toHaveValue('service');
    expect(screen.getByText('Suggested from the quote.')).toBeInTheDocument();
    // The stored reason does not depend on the title, so it stays while the title is retyped.
    await user.clear(screen.getByLabelText(/Procurement name/i));
    expect(screen.getByText('Suggested from the quote.')).toBeInTheDocument();
  });

  it('shows no reason on a blank new form until the title has text', async () => {
    const user = userEvent.setup();
    renderForm(<IntakeForm onSubmit={vi.fn()} />);
    expect(screen.queryByText(/No service period/)).not.toBeInTheDocument();
    await user.type(screen.getByLabelText(/Procurement name/i), 'Rack servers');
    expect(screen.getByText('No service period or service terms found.')).toBeInTheDocument();
  });

  it('announces the reason and ties it to the select', async () => {
    const user = userEvent.setup();
    renderForm(<IntakeForm onSubmit={vi.fn()} />);
    const select = screen.getByLabelText(/Requirement kind/i);
    const reason = document.getElementById(select.getAttribute('aria-describedby') ?? '');
    expect(reason).toHaveAttribute('aria-live', 'polite');
    await user.type(screen.getByLabelText(/Procurement name/i), 'Backup software subscription');
    expect(reason).toHaveTextContent("Found 'subscription' in the title.");
    expect(select).toHaveAccessibleDescription("Found 'subscription' in the title.");
  });

  it('a kind the person picks is not overwritten by a later title edit', async () => {
    const user = userEvent.setup();
    renderForm(<IntakeForm onSubmit={vi.fn()} />);
    await user.type(screen.getByLabelText(/Procurement name/i), 'Backup software');
    await user.selectOptions(screen.getByLabelText(/Requirement kind/i), 'supply');
    await user.type(screen.getByLabelText(/Procurement name/i), ' subscription renewal');
    expect(screen.getByLabelText(/Requirement kind/i)).toHaveValue('supply');
    expect(screen.queryByText(/Found '/)).not.toBeInTheDocument();
  });

  it('an existing intake left untouched re-sends its stored reason', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={{
      requisition_number: 'PR-9', procurement_name: 'Rack servers',
      requirement_kind: 'supply', requirement_kind_reason: 'Suggested from the quote.',
      delivery_schedule: '2026-07-01',
    }} />);
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({
      requirement_kind: 'supply', requirement_kind_reason: 'Suggested from the quote.',
    });
  });

  it('an existing intake whose kind is changed sends a null reason', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={{
      requisition_number: 'PR-9', procurement_name: 'Rack servers',
      requirement_kind: 'service', requirement_kind_reason: 'Suggested from the quote.',
      delivery_schedule: '2026-07-01',
    }} />);
    await user.selectOptions(screen.getByLabelText(/Requirement kind/i), 'supply');
    expect(screen.queryByText('Suggested from the quote.')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ requirement_kind: 'supply', requirement_kind_reason: null });
  });

  it('a failed Next as a service does not block a switch to supply', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={{
      requisition_number: 'PR-9', procurement_name: 'Janitorial', requirement_kind: 'service',
    }} />);
    await user.click(screen.getByRole('button', { name: /Next/i }));
    expect(await screen.findAllByText(/Required for a service/i)).toHaveLength(2);
    await user.selectOptions(screen.getByLabelText(/Requirement kind/i), 'supply');
    await user.type(screen.getByLabelText(/Delivery date/i), '2026-07-01');
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ requirement_kind: 'supply', delivery_schedule: '2026-07-01' });
  });

  it('a legacy free-text delivery value is shown, not kept, and a date is asked for', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={{
      requisition_number: 'PR-9', procurement_name: 'Rack servers',
      requirement_kind: 'supply', delivery_schedule: '30 days ARO',
    }} />);
    expect(screen.getByLabelText(/Delivery date/i)).toHaveValue('');
    expect(screen.getByText(/Previously entered: 30 days ARO/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Next/i }));
    expect(await screen.findByText(/Delivery date is required for a supply/i)).toBeInTheDocument();
    expect(submit).not.toHaveBeenCalled();
    await user.type(screen.getByLabelText(/Delivery date/i), '2026-07-01');
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ delivery_schedule: '2026-07-01' });
  });

  const legacyService = {
    requisition_number: 'PR-9', procurement_name: 'Janitorial', requirement_kind: 'service' as const,
    base_year_start: '2026-06-01', base_year_end: '2027-05-31', delivery_schedule: '30 days ARO',
  };

  it('a service leaves a legacy free-text delivery value as stored when no date is entered', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={legacyService} />);
    expect(screen.getByLabelText(/Delivery date/i)).toHaveValue('');
    expect(screen.getByText(/Previously entered: 30 days ARO/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).not.toHaveProperty('delivery_schedule');
  });

  it('a service replaces a legacy free-text delivery value once a date is entered', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={legacyService} />);
    await user.type(screen.getByLabelText(/Delivery date/i), '2026-07-01');
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ delivery_schedule: '2026-07-01' });
  });

  it('a service with no stored delivery value still sends the blank one', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={{ ...legacyService, delivery_schedule: undefined }} />);
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ delivery_schedule: '' });
  });

  it('shows stored numeric dates as ISO and keeps a legacy base-year value in view', () => {
    renderForm(<IntakeForm onSubmit={vi.fn()} initial={{
      requisition_number: 'PR-9', procurement_name: 'Janitorial', requirement_kind: 'service',
      delivery_schedule: '07/01/2026', base_year_start: '06/01/2026', base_year_end: 'TBD',
    }} />);
    expect(screen.getByLabelText(/Delivery date/i)).toHaveValue('2026-07-01');
    expect(screen.getByLabelText(/Base year start/i)).toHaveValue('2026-06-01');
    expect(screen.getByLabelText(/Base year end/i)).toHaveValue('');
    expect(screen.getByText('Previously entered: TBD')).toBeInTheDocument();
    expect(screen.getAllByText(/Previously entered/)).toHaveLength(1);
  });

  it('the override does not survive a switch to supply', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={{
      requisition_number: 'PR-9', procurement_name: 'Janitorial', requirement_kind: 'service',
    }} />);
    await user.click(screen.getByLabelText(/No Period of Performance/i));
    await user.selectOptions(screen.getByLabelText(/Requirement kind/i), 'supply');
    await user.type(screen.getByLabelText(/Delivery date/i), '2026-07-01');
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ requirement_kind: 'supply', no_period_of_performance: false });
  });

  it('a ticked override is sent for a service', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={{
      requisition_number: 'PR-9', procurement_name: 'Janitorial', requirement_kind: 'service',
    }} />);
    await user.click(screen.getByLabelText(/No Period of Performance/i));
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ requirement_kind: 'service', no_period_of_performance: true });
  });

  it('ticking the override after a failed Next clears the date errors', async () => {
    const user = userEvent.setup();
    renderForm(<IntakeForm onSubmit={vi.fn()} initial={{
      requisition_number: 'PR-9', procurement_name: 'Janitorial', requirement_kind: 'service',
    }} />);
    await user.click(screen.getByRole('button', { name: /Next/i }));
    expect(await screen.findAllByText(/Required for a service/i)).toHaveLength(2);
    await user.click(screen.getByLabelText(/No Period of Performance/i));
    await waitFor(() => expect(screen.queryByText(/Required for a service/i)).not.toBeInTheDocument());
    await user.click(screen.getByLabelText(/No Period of Performance/i));
    expect(await screen.findAllByText(/Required for a service/i)).toHaveLength(2);
  });

  it('switching a supply to a service after a failed Next clears the delivery error', async () => {
    const user = userEvent.setup();
    renderForm(<IntakeForm onSubmit={vi.fn()} initial={{
      requisition_number: 'PR-9', procurement_name: 'Rack servers', requirement_kind: 'supply',
    }} />);
    await user.click(screen.getByRole('button', { name: /Next/i }));
    expect(await screen.findByText(/Delivery date is required for a supply/i)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(/Requirement kind/i), 'service');
    await waitFor(() => expect(screen.queryByText(/Delivery date is required/i)).not.toBeInTheDocument());
    expect(await screen.findAllByText(/Required for a service/i)).toHaveLength(2);
  });

  it('rejects a base-year end before the start, and accepts equal dates', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={{
      requisition_number: 'PR-9', procurement_name: 'Janitorial', requirement_kind: 'service',
    }} />);
    await user.type(screen.getByLabelText(/Base year start/i), '2026-06-01');
    await user.type(screen.getByLabelText(/Base year end/i), '2026-05-31');
    await user.click(screen.getByRole('button', { name: /Next/i }));
    expect(await screen.findByText('End date must be on or after the start date')).toBeInTheDocument();
    expect(submit).not.toHaveBeenCalled();
    // Moving the start re-checks the end.
    await user.clear(screen.getByLabelText(/Base year start/i));
    await user.type(screen.getByLabelText(/Base year start/i), '2026-05-31');
    await waitFor(() => expect(screen.queryByText(/End date must be/)).not.toBeInTheDocument());
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ base_year_start: '2026-05-31', base_year_end: '2026-05-31' });
  });

  it('the override skips the date-order check', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={{
      requisition_number: 'PR-9', procurement_name: 'Janitorial', requirement_kind: 'service',
      base_year_start: '2026-06-01', base_year_end: '2026-05-31',
    }} />);
    await user.click(screen.getByLabelText(/No Period of Performance/i));
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
  });

  it('out-of-range option years show a message and block Next', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={{
      requisition_number: 'PR-9', procurement_name: 'Janitorial', requirement_kind: 'service',
      base_year_start: '2026-06-01', base_year_end: '2027-05-31',
    }} />);
    const optionYears = screen.getByLabelText(/Option years/i);
    await user.clear(optionYears);
    await user.type(optionYears, '7');
    await user.click(screen.getByRole('button', { name: /Next/i }));
    expect(await screen.findByText('Enter 0 to 4')).toBeInTheDocument();
    expect(submit).not.toHaveBeenCalled();
    await user.clear(optionYears);
    await user.type(optionYears, '-1');
    await user.click(screen.getByRole('button', { name: /Next/i }));
    expect(await screen.findByText('Enter 0 to 4')).toBeInTheDocument();
    expect(submit).not.toHaveBeenCalled();
    await user.clear(optionYears);
    await user.type(optionYears, '3');
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ option_years: 3 });
  });

  it('the override skips the option-years check and sends the stored value', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={{
      requisition_number: 'PR-9', procurement_name: 'Janitorial', requirement_kind: 'service',
      base_year_start: '2026-06-01', base_year_end: '2027-05-31', option_years: 2,
    }} />);
    const optionYears = screen.getByLabelText(/Option years/i);
    await user.clear(optionYears);
    await user.type(optionYears, '7');
    await user.click(screen.getByRole('button', { name: /Next/i }));
    expect(await screen.findByText('Enter 0 to 4')).toBeInTheDocument();
    // Ticking the override disables the input, and its message goes with it.
    await user.click(screen.getByLabelText(/No Period of Performance/i));
    expect(optionYears).toBeDisabled();
    await waitFor(() => expect(screen.queryByText('Enter 0 to 4')).not.toBeInTheDocument());
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ no_period_of_performance: true, option_years: 2 });
  });

  it('unticking the override checks the option years again', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={{
      requisition_number: 'PR-9', procurement_name: 'Janitorial', requirement_kind: 'service',
      base_year_start: '2026-06-01', base_year_end: '2027-05-31',
    }} />);
    await user.clear(screen.getByLabelText(/Option years/i));
    await user.type(screen.getByLabelText(/Option years/i), '7');
    await user.click(screen.getByLabelText(/No Period of Performance/i));
    await user.click(screen.getByLabelText(/No Period of Performance/i));
    await user.click(screen.getByRole('button', { name: /Next/i }));
    expect(await screen.findByText('Enter 0 to 4')).toBeInTheDocument();
    expect(submit).not.toHaveBeenCalled();
  });

  it('a supply sends the stored option years, not a hidden out-of-range entry', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} initial={{
      requisition_number: 'PR-9', procurement_name: 'Janitorial', requirement_kind: 'service',
      option_years: 2,
    }} />);
    await user.clear(screen.getByLabelText(/Option years/i));
    await user.type(screen.getByLabelText(/Option years/i), '9');
    await user.selectOptions(screen.getByLabelText(/Requirement kind/i), 'supply');
    await user.type(screen.getByLabelText(/Delivery date/i), '2026-07-01');
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ requirement_kind: 'supply', option_years: 2 });
  });

  it('a supply with no stored option years sends 0', async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    renderForm(<IntakeForm onSubmit={submit} />);
    await user.type(screen.getByLabelText(/Requisition number/i), 'PR-1');
    await user.type(screen.getByLabelText(/Procurement name/i), 'Janitorial services');
    await user.clear(screen.getByLabelText(/Option years/i));
    await user.type(screen.getByLabelText(/Option years/i), '9');
    await user.selectOptions(screen.getByLabelText(/Requirement kind/i), 'supply');
    await user.type(screen.getByLabelText(/Delivery date/i), '2026-07-01');
    await user.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0][0]).toMatchObject({ requirement_kind: 'supply', option_years: 0 });
  });
});
