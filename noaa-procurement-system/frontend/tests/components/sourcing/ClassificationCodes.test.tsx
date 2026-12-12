import { describe, expect, it } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { http, HttpResponse } from 'msw';
import { server } from '../../mocks/server';
import { ClassificationCodes } from '@/components/sourcing/ClassificationCodes';
import type { IntakeData } from '@/types';

const INTAKE: IntakeData = {
  requisition_number: 'PR-1', procurement_name: 'UPS', contract_type: 'FFP', requirement_kind: 'supply',
};

function renderCodes(intake: IntakeData = INTAKE) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><ClassificationCodes intakeId="PR-1" intake={intake} /></QueryClientProvider>);
}

function captureUpdates() {
  const bodies: unknown[] = [];
  server.use(http.put('*/api/intake/PR-1', async ({ request }) => {
    const body = await request.json();
    bodies.push(body);
    return HttpResponse.json({ id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'UPS', status: 'draft',
      created_at: '', updated_at: '', data: { ...INTAKE, ...(body as object) } });
  }));
  return bodies;
}

describe('ClassificationCodes', () => {
  it('saves a PSC on blur as the person\'s value', async () => {
    const bodies = captureUpdates();
    const user = userEvent.setup();
    renderCodes();
    await user.type(screen.getByLabelText('PSC'), '7025');
    await user.tab();
    await waitFor(() => expect(bodies).toEqual([{ psc_code: '7025', psc_code_reason: null }]));
  });

  it('refuses a malformed NAICS without saving', async () => {
    const bodies = captureUpdates();
    const user = userEvent.setup();
    renderCodes();
    await user.type(screen.getByLabelText('NAICS'), '3341');
    await user.tab();
    expect(await screen.findByText('A NAICS code is 6 digits, for example 334111.')).toBeInTheDocument();
    expect(bodies).toEqual([]);
  });

  it('shows the reason of a suggested value', () => {
    renderCodes({ ...INTAKE, psc_code: '7025', psc_code_reason: 'UPS units are ADP equipment.' });
    expect(screen.getByText('UPS units are ADP equipment.')).toBeInTheDocument();
  });

  it('adds and removes salient characteristics', async () => {
    const bodies = captureUpdates();
    const user = userEvent.setup();
    renderCodes({ ...INTAKE, salient_characteristics: ['1500 VA'], salient_characteristics_reason: 'x' });
    await user.type(screen.getByLabelText('Add a salient characteristic'), 'Rack mount{Enter}');
    await waitFor(() => expect(bodies[0]).toEqual({
      salient_characteristics: ['1500 VA', 'Rack mount'], salient_characteristics_reason: null }));
    await user.click(screen.getByRole('button', { name: 'Remove 1500 VA' }));
    await waitFor(() => expect(bodies[1]).toEqual({
      salient_characteristics: ['Rack mount'], salient_characteristics_reason: null }));
  });

  it('offers to suggest codes when all are empty', async () => {
    server.use(http.post('*/api/intake/PR-1/sourcing/suggest-fields', () =>
      HttpResponse.json({ detail: 'No language model is available to suggest codes.' }, { status: 503 })));
    const user = userEvent.setup();
    renderCodes();
    await user.click(screen.getByRole('button', { name: 'Suggest codes' }));
    expect(await screen.findByText('No language model is available to suggest codes.')).toBeInTheDocument();
  });

  it('says so when a suggestion yields nothing', async () => {
    server.use(http.post('*/api/intake/PR-1/sourcing/suggest-fields', () =>
      HttpResponse.json({ id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'UPS', status: 'draft',
        created_at: '', updated_at: '', data: INTAKE })));
    const user = userEvent.setup();
    renderCodes();
    await user.click(screen.getByRole('button', { name: 'Suggest codes' }));
    expect(await screen.findByRole('status')).toHaveTextContent('No codes could be suggested. Enter them by hand.');
  });

  it('shows Suggesting codes instead of the button while pending', () => {
    const qc = new QueryClient();
    render(<QueryClientProvider client={qc}><ClassificationCodes intakeId="PR-1" intake={INTAKE} suggestionPending /></QueryClientProvider>);
    expect(screen.getByText('Suggesting codes…')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Suggest codes' })).not.toBeInTheDocument();
  });

  it('does not offer suggestions once a code is set', () => {
    renderCodes({ ...INTAKE, naics_code: '334111' });
    expect(screen.queryByRole('button', { name: 'Suggest codes' })).not.toBeInTheDocument();
  });
});
