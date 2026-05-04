import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QuickStartReview } from '@/components/quickstart/QuickStartReview';
import type { IntakeData, ExtractedQuoteData } from '@/types';

const intakeFull: IntakeData = {
  requisition_number: 'PR-1',
  procurement_name: 'Widgets',
  contract_type: 'FFP',
  requirement_type: 'IT',
  current_step: 4,
  ird_number: '',
  ict_item_name: 'Widgets',
  system_name: 'Widgets',
  estimated_value: '45000',
  base_year_start: '2026-06-01',
  base_year_end: '2027-05-31',
  delivery_schedule: '2026-06-01',
  itia_number: 'ITIA-0-26-0001',
  fisma_id: 'NOAA3500',
  contact_name: 'Jenny Fox',
  contact_phone: '720-582-3707',
  contact_email: 'jenny.fox@noaa.gov',
  office: 'NOAA Global Systems Laboratory',
  section_508_applicable: true,
  is_renewal: false,
  is_sole_source: false,
  option_years: 0,
};

const quoteFull: ExtractedQuoteData = {
  vendor_name: 'Acme',
  total_amount: 45000,
  currency: 'USD',
  line_items: [],
  period_start: '2026-06-01',
  period_end: '2027-05-31',
  confidence_score: 0.9,
};

function renderReview(props: Partial<React.ComponentProps<typeof QuickStartReview>> = {}) {
  return render(
    <MemoryRouter>
      <QuickStartReview
        intakeId="PR-1"
        quoteId="q1"
        intake={intakeFull}
        quote={quoteFull}
        gaps={[]}
        onGenerate={vi.fn()}
        isGenerating={false}
        {...props}
      />
    </MemoryRouter>,
  );
}

describe('QuickStartReview', () => {
  it('renders both cards with derived values', () => {
    renderReview();
    // Multiple inputs hold 'Widgets' (procurement_name, ict_item_name, system_name) — assert all are present.
    expect(screen.getAllByDisplayValue('Widgets').length).toBeGreaterThanOrEqual(3);
    // Both intake.estimated_value and quote.total_amount are 45000 — at least one input shows it.
    expect(screen.getAllByDisplayValue('45000').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByDisplayValue('Acme')).toBeInTheDocument();
  });

  it('enables Generate when no gaps', () => {
    renderReview();
    expect(screen.getByRole('button', { name: /generate package/i })).toBeEnabled();
  });

  it('disables Generate when gaps are present', () => {
    renderReview({ intake: { ...intakeFull, estimated_value: '' }, gaps: ['estimated_value'] });
    expect(screen.getByRole('button', { name: /generate package/i })).toBeDisabled();
  });

  it('shows gap marker text on flagged intake field', () => {
    renderReview({ gaps: ['estimated_value'] });
    expect(screen.getByText(/extraction didn't find this/i)).toBeInTheDocument();
  });

  it('shows gap marker on vendor_name when flagged', () => {
    renderReview({ gaps: ['vendor_name'] });
    expect(screen.getByText(/extraction didn't find this/i)).toBeInTheDocument();
  });

  it('"Edit in full wizard" link navigates to /new/:intakeId', () => {
    renderReview();
    const link = screen.getByRole('link', { name: /edit in full wizard/i });
    expect(link).toHaveAttribute('href', '/new/PR-1');
  });

  it('calls onGenerate with current form values when Generate clicked', async () => {
    const onGenerate = vi.fn();
    renderReview({ onGenerate });
    await userEvent.click(screen.getByRole('button', { name: /generate package/i }));
    expect(onGenerate).toHaveBeenCalledOnce();
    const arg = onGenerate.mock.calls[0][0];
    expect(arg.intake.procurement_name).toBe('Widgets');
    expect(arg.quote.vendor_name).toBe('Acme');
    expect(arg.intakeDirty).toBe(false);
    expect(arg.quoteDirty).toBe(false);
  });

  it('enables Generate after the user fills a gap-marker intake field', async () => {
    renderReview({
      intake: { ...intakeFull, estimated_value: '' },  // gap field empty
      gaps: ['estimated_value'],
    });
    expect(screen.getByRole('button', { name: /generate package/i })).toBeDisabled();
    // Fill the field
    await userEvent.type(screen.getByLabelText(/estimated value/i), '1234');
    expect(screen.getByRole('button', { name: /generate package/i })).toBeEnabled();
  });

  it('marks intakeDirty when an intake field is edited', async () => {
    const onGenerate = vi.fn();
    renderReview({ onGenerate });
    const titleInput = screen.getByLabelText(/procurement title/i);
    await userEvent.clear(titleInput);
    await userEvent.type(titleInput, 'New Title');
    await userEvent.click(screen.getByRole('button', { name: /generate package/i }));
    expect(onGenerate.mock.calls[0][0].intakeDirty).toBe(true);
  });

  it('shows a reminder to save quote edits before generating', () => {
    renderReview();
    expect(screen.getByText(/click "save" in the quote card/i)).toBeInTheDocument();
  });
});
