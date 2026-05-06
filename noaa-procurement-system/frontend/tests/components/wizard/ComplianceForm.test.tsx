import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ComplianceForm } from '@/components/wizard/ComplianceForm';
import type { IntakeData } from '@/types';

function renderForm(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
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

describe('ComplianceForm — ITIA threshold validation', () => {
  // Threshold defaults from the msw handlers' SAMPLE_DEFAULTS.itia (150_000).
  const aboveThreshold: Partial<IntakeData> = {
    is_it_purchase: true,
    estimated_value: '200000',
    itia_number: '',
  };
  const atThreshold: Partial<IntakeData> = {
    is_it_purchase: true,
    estimated_value: '150000',
    itia_number: '',
  };

  it('blocks submit when IT purchase + value above threshold + ITIA empty', async () => {
    const onSubmit = vi.fn();
    renderForm(
      <ComplianceForm onSubmit={onSubmit} onBack={vi.fn()} initial={aboveThreshold} />,
    );
    // useDefaults is loaded from msw — wait for the validator to pick up the threshold.
    await waitFor(() => {
      expect(screen.getByText(/needs a unique ITIA number/i)).toBeInTheDocument();
    });

    await userEvent.click(screen.getByRole('button', { name: /next/i }));
    await waitFor(() => {
      expect(screen.getByText(/requires a unique ITIA number/i)).toBeInTheDocument();
    });
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('allows submit when IT purchase + value above threshold + ITIA filled', async () => {
    const onSubmit = vi.fn();
    renderForm(
      <ComplianceForm
        onSubmit={onSubmit}
        onBack={vi.fn()}
        initial={{ ...aboveThreshold, itia_number: 'ITIA-3-26-0042' }}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /next/i }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
  });

  it('allows submit when IT purchase + value AT threshold + ITIA empty (boundary inclusive)', async () => {
    const onSubmit = vi.fn();
    renderForm(
      <ComplianceForm onSubmit={onSubmit} onBack={vi.fn()} initial={atThreshold} />,
    );
    await userEvent.click(screen.getByRole('button', { name: /next/i }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
  });

  it('does not require ITIA when not an IT purchase, even above threshold', async () => {
    const onSubmit = vi.fn();
    renderForm(
      <ComplianceForm
        onSubmit={onSubmit}
        onBack={vi.fn()}
        initial={{ ...aboveThreshold, is_it_purchase: false }}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /next/i }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
  });
});
