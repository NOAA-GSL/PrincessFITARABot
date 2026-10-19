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

const sourcing = (overrides: Partial<SourcingResponse> = {}): SourcingResponse => ({
  intake_id: 'PR-1', revision: 1, created_at: '', updated_at: '', sam_configured: true,
  warnings: ['Agency inventory has not been confirmed as checked (FAR 8.002).'],
  entries: [
    { id: 'line-a', subject: 'line', line_id: 'a', item: ['Smart-UPS 1500', 'SMT1500C', 'APC'],
      checks: { sam_manufacturer: { status: 'done', sam: { match: 'ambiguous', candidates: [
        { legal_name: 'APC Inc', uei: 'UEI1', small_naics: [] },
        { legal_name: 'APC Logistics', uei: 'UEI2', small_naics: [] }] } } } },
    { id: 'line-b', subject: 'line', line_id: 'b', item: ['Cable', '', 'Zxqv'],
      checks: { sam_manufacturer: { status: 'done', sam: { match: 'not_found', candidates: [] } } } },
  ],
  ...overrides,
});

function renderSection(data: SourcingResponse = sourcing()) {
  server.use(http.get('*/api/intake/PR-1/sourcing', () => HttpResponse.json(data)));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><SourcingSection intakeId="PR-1" intake={INTAKE} /></QueryClientProvider>);
}

describe('SourcingSection', () => {
  it('shows each line, its SAM status and the warnings', async () => {
    renderSection();
    expect(await screen.findByText('Smart-UPS 1500')).toBeInTheDocument();
    expect(screen.getByText('Several SAM registrations could be this company.')).toBeInTheDocument();
    expect(screen.getByText(/Not found in SAM/)).toBeInTheDocument();
    expect(screen.getByText('Agency inventory has not been confirmed as checked (FAR 8.002).')).toBeInTheDocument();
  });

  it('saves a person-check when ticked', async () => {
    const bodies: unknown[] = [];
    server.use(http.put('*/api/intake/PR-1', async ({ request }) => {
      const body = await request.json();
      bodies.push(body);
      return HttpResponse.json({ id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'UPS',
        status: 'draft', created_at: '', updated_at: '', data: { ...INTAKE, ...(body as object) } });
    }));
    const user = userEvent.setup();
    renderSection();
    await user.click(await screen.findByLabelText('I checked agency inventory'));
    await waitFor(() => expect(bodies).toEqual([{ checked_agency_inventory: true }]));
  });

  it('picks a registration among several', async () => {
    const decisions: unknown[] = [];
    server.use(http.put('*/api/intake/PR-1/sourcing/line-a/sam_manufacturer/decision', async ({ request }) => {
      decisions.push(await request.json());
      return HttpResponse.json(sourcing({ revision: 2 }));
    }));
    const user = userEvent.setup();
    renderSection();
    await user.click(await screen.findByLabelText(/APC Logistics/));
    await user.click(screen.getByRole('button', { name: 'Save choice' }));
    await waitFor(() => expect(decisions).toEqual([{ kind: 'sam_pick', uei: 'UEI2' }]));
  });

  it('notes a company SAM did not find', async () => {
    const decisions: unknown[] = [];
    server.use(http.put('*/api/intake/PR-1/sourcing/line-b/sam_manufacturer/decision', async ({ request }) => {
      decisions.push(await request.json());
      return HttpResponse.json(sourcing({ revision: 2 }));
    }));
    const user = userEvent.setup();
    renderSection();
    await user.click(await screen.findByRole('button', { name: 'Noted' }));
    await waitFor(() => expect(decisions).toEqual([{ kind: 'noted', comment: null }]));
  });

  it('checks again', async () => {
    const runs: unknown[] = [];
    server.use(http.post('*/api/intake/PR-1/sourcing/run', async ({ request }) => {
      runs.push(await request.json());
      return HttpResponse.json(sourcing({ revision: 2 }), { status: 202 });
    }));
    const user = userEvent.setup();
    renderSection();
    await user.click(await screen.findByRole('button', { name: 'Check again' }));
    await waitFor(() => expect(runs).toEqual([{ force: true }]));
  });

  it('says once, in the warning, that SAM is not set up', async () => {
    const msg = 'SAM lookups are not set up; check manufacturers and vendors at sam.gov.';
    renderSection(sourcing({ sam_configured: false, entries: [], warnings: [msg] }));
    expect(await screen.findByText(/SAM lookups are not set up/)).toBeInTheDocument();
    expect(screen.getAllByText(/SAM lookups are not set up/)).toHaveLength(1);
    expect(screen.getByRole('link', { name: 'sam.gov' })).toHaveAttribute('href', 'https://sam.gov');
  });

  it('shows the DBA name of each candidate', async () => {
    const data = sourcing();
    data.entries[0].checks.sam_manufacturer!.sam!.candidates[0].dba_name = 'American Power';
    renderSection(data);
    expect(await screen.findByText(/APC Inc \(DBA American Power\)/)).toBeInTheDocument();
  });

  it('replaces Suggest codes while a suggestion is pending', async () => {
    renderSection(sourcing({ suggestion_pending: true }));
    expect(await screen.findByText('Suggesting codes…')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Suggest codes' })).not.toBeInTheDocument();
  });
});
