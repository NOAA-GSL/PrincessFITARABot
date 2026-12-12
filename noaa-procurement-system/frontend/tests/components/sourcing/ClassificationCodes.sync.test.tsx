import { describe, expect, it, vi } from 'vitest';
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

function setup(intake: IntakeData = INTAKE) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const tree = (i: IntakeData) => (
    <QueryClientProvider client={qc}><ClassificationCodes intakeId="PR-1" intake={i} /></QueryClientProvider>);
  const view = render(tree(intake));
  return { ...view, again: (i: IntakeData) => view.rerender(tree(i)) };
}

function capture() {
  const bodies: unknown[] = [];
  server.use(http.put('*/api/intake/PR-1', async ({ request }) => {
    const body = await request.json();
    bodies.push(body);
    return HttpResponse.json({ id: 'PR-1', requisition_number: 'PR-1', procurement_name: 'UPS', status: 'draft',
      created_at: '', updated_at: '', data: { ...INTAKE, ...(body as object) } });
  }));
  return bodies;
}

const failing = () => server.use(http.put('*/api/intake/PR-1', () =>
  HttpResponse.json({ detail: 'boom' }, { status: 500 })));

describe('ClassificationCodes reasons and saves', () => {
  it('sends nothing when a suggested code is blurred unchanged, and keeps its reason', async () => {
    const bodies = capture();
    const user = userEvent.setup();
    setup({ ...INTAKE, psc_code: '7025', psc_code_reason: 'ADP equipment.' });
    await user.click(screen.getByLabelText('PSC'));
    await user.tab();
    expect(bodies).toEqual([]);
    expect(screen.getByText('ADP equipment.')).toBeInTheDocument();
  });

  it('hides the reason once the field is edited', async () => {
    const user = userEvent.setup();
    setup({ ...INTAKE, psc_code: '7025', psc_code_reason: 'ADP equipment.' });
    await user.type(screen.getByLabelText('PSC'), 'X');
    expect(screen.queryByText('ADP equipment.')).not.toBeInTheDocument();
  });

  it('saves on Enter in a code field', async () => {
    const bodies = capture();
    const user = userEvent.setup();
    setup();
    await user.type(screen.getByLabelText('NAICS'), '334111{Enter}');
    await waitFor(() => expect(bodies).toEqual([{ naics_code: '334111', naics_code_reason: null }]));
  });

  it('puts the previous code back when the save fails', async () => {
    failing();
    const user = userEvent.setup();
    setup({ ...INTAKE, psc_code: '7025' });
    const psc = screen.getByLabelText('PSC');
    await user.clear(psc);
    await user.type(psc, '7110');
    await user.tab();
    await waitFor(() => expect(psc).toHaveValue('7025'));
  });

  it('puts the previous list back when a chip save fails', async () => {
    failing();
    const user = userEvent.setup();
    setup({ ...INTAKE, salient_characteristics: ['1500 VA'] });
    await user.type(screen.getByLabelText('Add a salient characteristic'), 'Rack mount{Enter}');
    await waitFor(() => expect(screen.queryByText('Rack mount')).not.toBeInTheDocument());
    expect(screen.getByText('1500 VA')).toBeInTheDocument();
  });
});

describe('ClassificationCodes follows the intake', () => {
  it('adopts codes that arrive from the intake', () => {
    const { again } = setup();
    again({ ...INTAKE, psc_code: '7025', naics_code: '334111', salient_characteristics: ['1500 VA'] });
    expect(screen.getByLabelText('PSC')).toHaveValue('7025');
    expect(screen.getByLabelText('NAICS')).toHaveValue('334111');
    expect(screen.getByText('1500 VA')).toBeInTheDocument();
  });

  it('does not overwrite a field the person is editing', async () => {
    const user = userEvent.setup();
    const { again } = setup();
    await user.type(screen.getByLabelText('PSC'), '71');
    again({ ...INTAKE, psc_code: '7025' });
    expect(screen.getByLabelText('PSC')).toHaveValue('71');
  });

  it('does not overwrite a typed value after blur before it is saved or invalid', async () => {
    const user = userEvent.setup();
    const { again } = setup();
    await user.type(screen.getByLabelText('NAICS'), '33');
    await user.tab();
    again({ ...INTAKE, naics_code: '334111' });
    expect(screen.getByLabelText('NAICS')).toHaveValue('33');
  });
});

describe('suggest-fields 503', () => {
  it('is worded inline and not toasted', async () => {
    const { MutationCache } = await import('@tanstack/react-query');
    const { onMutationError } = await import('@/lib/queryClient');
    const { toast } = await import('@/lib/toast');
    const spy = vi.spyOn(toast, 'error').mockImplementation(() => undefined);
    server.use(http.post('*/api/intake/PR-1/sourcing/suggest-fields', () =>
      HttpResponse.json({ detail: 'x' }, { status: 503 })));
    const qc = new QueryClient({ mutationCache: new MutationCache({ onError: onMutationError }) });
    render(<QueryClientProvider client={qc}><ClassificationCodes intakeId="PR-1" intake={INTAKE} /></QueryClientProvider>);
    await userEvent.click(screen.getByRole('button', { name: 'Suggest codes' }));
    expect(await screen.findByText('No language model is available to suggest codes.')).toBeInTheDocument();
    expect(spy).not.toHaveBeenCalled();
    spy.mockRestore();
  });
});

describe('suggestions arriving while focused', () => {
  it('adopts them on blur without saving', async () => {
    const bodies = capture();
    const user = userEvent.setup();
    const { again } = setup();
    await user.click(screen.getByLabelText('PSC'));
    again({ ...INTAKE, psc_code: '7025' });
    expect(screen.getByLabelText('PSC')).toHaveValue('');
    await user.tab();
    await waitFor(() => expect(screen.getByLabelText('PSC')).toHaveValue('7025'));
    expect(bodies).toEqual([]);
  });
});
