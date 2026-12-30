import { describe, expect, it } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { http, HttpResponse } from 'msw';
import { server } from '../../mocks/server';
import { SourcingSection } from '@/components/sourcing/SourcingSection';
import type { IntakeData, SourcingResponse } from '@/types';

const INTAKE: IntakeData = {
  requisition_number: 'PR-1', procurement_name: 'UPS', contract_type: 'FFP', requirement_kind: 'supply',
};

const cand = [
  { legal_name: 'APC Inc', uei: 'UEI1', small_naics: [] },
  { legal_name: 'APC Logistics', uei: 'UEI2', small_naics: [] },
];

const base = (entries: SourcingResponse['entries']): SourcingResponse => ({
  intake_id: 'PR-1', revision: 1, created_at: '', updated_at: '', sam_configured: true, warnings: ['W1'],
  suggestion_pending: false, intake_updated_at: null, entries,
});

const ambiguous = base([{ id: 'line-a', subject: 'line', line_id: 'a', item: ['UPS', '', 'APC'],
  checks: { sam_manufacturer: { status: 'done', sam: { match: 'ambiguous', candidates: cand } } } }]);

function renderSection(data: SourcingResponse, props: { compact?: boolean; intake?: IntakeData } = {}) {
  server.use(http.get('*/api/intake/PR-1/sourcing', () => HttpResponse.json(data)));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const tree = (intake: IntakeData) => (
    <QueryClientProvider client={qc}>
      <SourcingSection intakeId="PR-1" intake={intake} compact={props.compact} />
    </QueryClientProvider>);
  const view = render(tree(props.intake ?? INTAKE));
  return { ...view, again: (i: IntakeData) => view.rerender(tree(i)) };
}

describe('SourcingSection decisions and layout', () => {
  it('sends uei null for "None of these"', async () => {
    const decisions: unknown[] = [];
    server.use(http.put('*/api/intake/PR-1/sourcing/line-a/sam_manufacturer/decision', async ({ request }) => {
      decisions.push(await request.json());
      return HttpResponse.json(ambiguous);
    }));
    const user = userEvent.setup();
    renderSection(ambiguous);
    await user.click(await screen.findByLabelText('None of these'));
    await user.click(screen.getByRole('button', { name: 'Save choice' }));
    await waitFor(() => expect(decisions).toEqual([{ kind: 'sam_pick', uei: null }]));
  });

  it('shows Change on a decided row and clears the decision', async () => {
    let deleted = 0;
    server.use(http.delete('*/api/intake/PR-1/sourcing/line-a/sam_manufacturer/decision', () => {
      deleted += 1;
      return HttpResponse.json(ambiguous);
    }));
    const user = userEvent.setup();
    const decided = base([{ id: 'line-a', subject: 'line', line_id: 'a', item: ['UPS', '', 'APC'],
      checks: { sam_manufacturer: { status: 'done', sam: { match: 'ambiguous', candidates: cand },
        decision: { kind: 'sam_pick', uei: 'UEI1' } } } }]);
    renderSection(decided);
    await user.click(await screen.findByRole('button', { name: 'Change' }));
    await waitFor(() => expect(deleted).toBe(1));
  });

  it('hides the rows in compact mode until Show details', async () => {
    const user = userEvent.setup();
    renderSection(ambiguous, { compact: true });
    expect(await screen.findByText('W1')).toBeInTheDocument();
    expect(screen.queryByText('Several SAM registrations could be this company.')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Show details' }));
    expect(screen.getByText('Several SAM registrations could be this company.')).toBeInTheDocument();
  });

  it('titles a vendor entry', async () => {
    renderSection(base([{ id: 'vendor', subject: 'vendor', vendor_name: 'Acme Services', item: ['Acme Services', '', ''],
      checks: { sam_vendor: { status: 'done', sam: { match: 'not_found', candidates: [] } } } }]));
    expect(await screen.findByText('Vendor: Acme Services')).toBeInTheDocument();
  });

  it('puts a person-check back when the save fails', async () => {
    server.use(http.put('*/api/intake/PR-1', () => HttpResponse.json({ detail: 'x' }, { status: 500 })));
    const user = userEvent.setup();
    renderSection(base([]));
    const box = await screen.findByLabelText('I checked agency inventory');
    await user.click(box);
    await waitFor(() => expect(box).not.toBeChecked());
  });

  it('follows a person-check that changes in the intake', async () => {
    const { again } = renderSection(base([]));
    const box = await screen.findByLabelText('I checked excess property (GSAXcess)');
    expect(box).not.toBeChecked();
    again({ ...INTAKE, checked_excess_property: true });
    await waitFor(() => expect(box).toBeChecked());
  });

  it('gives each row control a name tied to its row', async () => {
    renderSection(ambiguous);
    const save = await screen.findByRole('button', { name: 'Save choice' });
    expect(save).toHaveAccessibleDescription('UPS');
  });
});

describe('SourcingSection with a pending suggestion', () => {
  it('still allows Check again', async () => {
    renderSection({ ...ambiguous, suggestion_pending: true });
    expect(await screen.findByRole('button', { name: 'Check again' })).toBeEnabled();
  });
});
