import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { makeEstimate, makeLine, makePricedLine, makeSource } from '../../mocks/estimate';
import { EstimateLineRow } from '@/components/estimate/EstimateLineRow';
import { toast } from '@/lib/toast';
import type { EstimateMutations } from '@/hooks/useEstimate';
import type { EstimateLine } from '@/types';

type MutationName = keyof EstimateMutations;

// Stand-ins for the hook's mutations: each resolves at once and reports success
// to the caller's own onSuccess, which is all the row relies on.
function makeMutations(pending: MutationName[] = []): EstimateMutations {
  const names: MutationName[] = [
    'seed', 'research', 'addLine', 'updateLine', 'deleteLine', 'addSource', 'updateSource',
    'deleteSource',
  ];
  return Object.fromEntries(names.map((name) => [name, {
    mutate: vi.fn((_vars: unknown, options?: { onSuccess?: () => void }) => options?.onSuccess?.()),
    mutateAsync: vi.fn().mockResolvedValue(makeEstimate()),
    isPending: pending.includes(name),
  }])) as unknown as EstimateMutations;
}

function renderRow(line: EstimateLine, mutations = makeMutations()) {
  const view = render(<ul><EstimateLineRow line={line} mutations={mutations} /></ul>);
  return {
    mutations,
    // A new `line` prop, as a refetch or a save from elsewhere would deliver.
    setLine: (next: EstimateLine) =>
      view.rerender(<ul><EstimateLineRow line={next} mutations={mutations} /></ul>),
  };
}

async function expand(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: /show details/i }));
}

const descriptionInput = () => screen.getByLabelText(/^description/i);
const quantityInput = () => screen.getByLabelText(/^quantity/i);

afterEach(() => vi.restoreAllMocks());

describe('EstimateLineRow — item form', () => {
  it('follows a later outside change to a field the user edited and saved', async () => {
    vi.spyOn(toast, 'success').mockImplementation(() => '');
    const { mutations, setLine } = renderRow(makeLine());
    const user = userEvent.setup();
    await expand(user);

    await user.clear(descriptionInput());
    await user.type(descriptionInput(), 'Rack server 2U');
    await user.click(screen.getByRole('button', { name: /save item/i }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Item saved'));
    expect(mutations.updateLine.mutateAsync).toHaveBeenCalledWith({
      lineId: 'l1',
      data: { description: 'Rack server 2U', part_number: 'RS-900', manufacturer: null, quantity: 2 },
    });
    setLine(makeLine({ description: 'Rack server 2U' }));
    expect(descriptionInput()).toHaveValue('Rack server 2U');

    // The line is then renamed somewhere else.
    setLine(makeLine({ description: 'Blade server' }));
    await waitFor(() => expect(descriptionInput()).toHaveValue('Blade server'));
  });

  it('follows an outside change when the saved value reaches the row before the save settles', async () => {
    vi.spyOn(toast, 'success').mockImplementation(() => '');
    let settle: () => void = () => {};
    const mutations = makeMutations();
    vi.mocked(mutations.updateLine.mutateAsync).mockReturnValue(
      new Promise((resolve) => { settle = () => resolve(makeEstimate()); }),
    );
    const { setLine } = renderRow(makeLine(), mutations);
    const user = userEvent.setup();
    await expand(user);

    await user.clear(descriptionInput());
    await user.type(descriptionInput(), 'Rack server 2U');
    await user.click(screen.getByRole('button', { name: /save item/i }));
    await waitFor(() => expect(mutations.updateLine.mutateAsync).toHaveBeenCalled());
    setLine(makeLine({ description: 'Rack server 2U' }));
    settle();
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Item saved'));

    setLine(makeLine({ description: 'Blade server' }));
    await waitFor(() => expect(descriptionInput()).toHaveValue('Blade server'));
  });

  it('keeps what the user is typing when the line changes from outside', async () => {
    const { setLine } = renderRow(makeLine());
    const user = userEvent.setup();
    await expand(user);

    await user.clear(descriptionInput());
    await user.type(descriptionInput(), 'Rack server 2U');

    setLine(makeLine({ description: 'Blade server', quantity: 5 }));
    // The untouched field follows the line; the one being edited is left alone.
    await waitFor(() => expect(quantityInput()).toHaveValue(5));
    expect(descriptionInput()).toHaveValue('Rack server 2U');
  });

  it('caps the quantity at 1,000,000', async () => {
    vi.spyOn(toast, 'success').mockImplementation(() => '');
    const { mutations } = renderRow(makeLine());
    const user = userEvent.setup();
    await expand(user);

    await user.clear(quantityInput());
    await user.type(quantityInput(), '1000001');
    await user.click(screen.getByRole('button', { name: /save item/i }));
    expect(await screen.findByText('Quantity must be at most 1,000,000')).toBeInTheDocument();
    expect(mutations.updateLine.mutateAsync).not.toHaveBeenCalled();

    await user.clear(quantityInput());
    await user.type(quantityInput(), '1000000');
    await user.click(screen.getByRole('button', { name: /save item/i }));
    await waitFor(() => expect(mutations.updateLine.mutateAsync).toHaveBeenCalledWith({
      lineId: 'l1',
      data: { description: 'Rack server', part_number: 'RS-900', manufacturer: null, quantity: 1_000_000 },
    }));
  });

  it('makes the item inputs read-only while a save is in flight', async () => {
    renderRow(makeLine(), makeMutations(['updateLine']));
    await expand(userEvent.setup());

    for (const label of [/^description/i, /^part number/i, /^quantity/i, /^manufacturer/i]) {
      expect(screen.getByLabelText(label)).toHaveAttribute('readonly');
    }
  });

  it('leaves the item inputs editable when nothing is being saved', async () => {
    renderRow(makeLine());
    await expand(userEvent.setup());

    for (const label of [/^description/i, /^part number/i, /^quantity/i, /^manufacturer/i]) {
      expect(screen.getByLabelText(label)).not.toHaveAttribute('readonly');
    }
  });
});

describe('EstimateLineRow — prices', () => {
  it('shows the selected price on the line and the suggested median beside the override', async () => {
    renderRow(makePricedLine({
      sources: [makeSource(), makeSource({ id: 's2', name: 'CDW', unit_price: 120 })],
      suggested_unit_price: 110,
      manual_unit_price: 90, manual_note: 'Excludes rack kit',
      selected_unit_price: 90, price_basis: 'override', extended_price: 180,
    }));
    await expand(userEvent.setup());

    expect(screen.getByText('$90.00 each')).toBeInTheDocument();
    expect(screen.getByText('Override')).toBeInTheDocument();
    expect(screen.getByText(/suggested price \(median of 2 sources\)/i)).toHaveTextContent('$110.00');
  });
});

describe('EstimateLineRow — notices when the backend drops a manual price', () => {
  const overridden = (sources = [makeSource()]) => makePricedLine({
    sources,
    manual_unit_price: 90, manual_note: 'Excludes rack kit',
    selected_unit_price: 90, price_basis: 'override', extended_price: 180,
  });

  async function addSource(user: ReturnType<typeof userEvent.setup>) {
    await user.click(screen.getByRole('button', { name: /^add source$/i }));
    await user.type(screen.getByLabelText(/source name/i), 'GSA Advantage');
    await user.type(screen.getByLabelText(/link or reference/i), 'https://www.gsaadvantage.gov/item/123');
    await user.type(screen.getByLabelText(/^unit price/i, { selector: '#new-src-l1-price' }), '100');
    await user.click(screen.getAllByRole('button', { name: /^add source$/i }).at(-1)!);
  }

  it('says the override went when its last source is removed', async () => {
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    const { mutations } = renderRow(overridden());
    const user = userEvent.setup();
    await expand(user);

    await user.click(screen.getByRole('button', { name: /remove source gsa advantage/i }));

    expect(mutations.deleteSource.mutate).toHaveBeenCalledWith(
      { lineId: 'l1', sourceId: 's1' }, expect.anything(),
    );
    expect(toast.info).toHaveBeenCalledWith(
      'The override was removed along with its last source. Price this line again.',
    );
  });

  it('says nothing when a source is removed and the override still has one', async () => {
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    const { mutations } = renderRow(overridden([makeSource(), makeSource({ id: 's2', name: 'CDW' })]));
    const user = userEvent.setup();
    await expand(user);

    await user.click(screen.getByRole('button', { name: /remove source cdw/i }));

    expect(mutations.deleteSource.mutate).toHaveBeenCalled();
    expect(toast.info).not.toHaveBeenCalled();
  });

  it('says nothing when the last source of a line without an override is removed', async () => {
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    const { mutations } = renderRow(makePricedLine());
    const user = userEvent.setup();
    await expand(user);

    await user.click(screen.getByRole('button', { name: /remove source gsa advantage/i }));

    expect(mutations.deleteSource.mutate).toHaveBeenCalled();
    expect(toast.info).not.toHaveBeenCalled();
  });

  it('says the hand-entered price was replaced when the first source is added', async () => {
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    const { mutations } = renderRow(makeLine({
      manual_unit_price: 15, manual_note: 'Custom part',
      selected_unit_price: 15, price_basis: 'unsourced', extended_price: 30, priced: true,
    }));
    const user = userEvent.setup();
    await expand(user);

    await addSource(user);

    await waitFor(() => expect(toast.info).toHaveBeenCalledWith(
      'The hand-entered price was replaced by the new source.',
    ));
    expect(mutations.addSource.mutateAsync).toHaveBeenCalledWith({
      lineId: 'l1', source: expect.objectContaining({ name: 'GSA Advantage', unit_price: 100 }),
    });
  });

  it('says nothing when a source is added to a line with no hand-entered price', async () => {
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    const { mutations } = renderRow(makeLine());
    const user = userEvent.setup();
    await expand(user);

    await addSource(user);

    await waitFor(() => expect(mutations.addSource.mutateAsync).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByLabelText(/source name/i)).not.toBeInTheDocument());
    expect(toast.info).not.toHaveBeenCalled();
  });

  it('says nothing when a further source is added under an override', async () => {
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    const { mutations } = renderRow(overridden());
    const user = userEvent.setup();
    await expand(user);

    await addSource(user);

    await waitFor(() => expect(mutations.addSource.mutateAsync).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByLabelText(/source name/i)).not.toBeInTheDocument());
    expect(toast.info).not.toHaveBeenCalled();
  });
});
