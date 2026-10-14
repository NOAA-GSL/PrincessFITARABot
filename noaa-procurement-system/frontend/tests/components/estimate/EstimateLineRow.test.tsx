import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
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
    'deleteSource', 'applyQuotePrices', 'removeQuotePrice',
  ];
  return Object.fromEntries(names.map((name) => [name, {
    mutate: vi.fn((_vars: unknown, options?: { onSuccess?: () => void }) => options?.onSuccess?.()),
    mutateAsync: vi.fn().mockResolvedValue(makeEstimate()),
    isPending: pending.includes(name),
  }])) as unknown as EstimateMutations;
}

function renderRow(line: EstimateLine, mutations = makeMutations(), researchAvailable = false) {
  const view = render(
    <ul><EstimateLineRow line={line} mutations={mutations} researchAvailable={researchAvailable} /></ul>,
  );
  return {
    mutations,
    // A new `line` prop, as a refetch or a save from elsewhere would deliver.
    setLine: (next: EstimateLine) => view.rerender(
      <ul><EstimateLineRow line={next} mutations={mutations} researchAvailable={researchAvailable} /></ul>,
    ),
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

describe('EstimateLineRow — research', () => {
  it('shows that a line is being researched', () => {
    renderRow(makeLine({ research_status: 'running' }), makeMutations(), true);
    expect(screen.getByText('Researching...')).toBeInTheDocument();
    expect(screen.queryByText('Not priced')).not.toBeInTheDocument();
  });

  it('marks sources the agent found', async () => {
    const user = userEvent.setup();
    renderRow(makePricedLine({
      sources: [makeSource({ found_by: 'agent' }), makeSource({ id: 's2', name: 'Typed in' })],
    }));
    await expand(user);
    expect(screen.getAllByText('Found by agent')).toHaveLength(1);
  });

  it('says when the agent found nothing and searches again from the collapsed row', async () => {
    const user = userEvent.setup();
    const { mutations } = renderRow(
      makeLine({ research_status: 'done', research_note: 'No independent pricing found' }),
      makeMutations(), true,
    );
    // No need to open the row first.
    await user.click(screen.getByRole('button', { name: 'Search again for Rack server' }));
    expect(mutations.research.mutate).toHaveBeenCalledWith({ line_ids: ['l1'], force: true });

    await expand(user);
    expect(screen.getByText(/found no independent pricing for this item/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /try again/i })).not.toBeInTheDocument();
  });

  it('moves focus to the row\'s toggle when "Search again" is clicked', async () => {
    const user = userEvent.setup();
    renderRow(
      makeLine({ research_status: 'failed', research_note: 'Research timed out' }),
      makeMutations(), true,
    );
    await user.click(screen.getByRole('button', { name: 'Search again for Rack server' }));
    expect(screen.getByRole('button', { name: /show details for rack server/i })).toHaveFocus();
  });

  it('disables "Search again" while a research request is being sent', () => {
    renderRow(
      makeLine({ research_status: 'done', research_note: 'No independent pricing found' }),
      makeMutations(['research']), true,
    );
    expect(screen.getByRole('button', { name: 'Search again for Rack server' })).toBeDisabled();
  });

  it('drops the notice once the user has added a source of their own', async () => {
    const user = userEvent.setup();
    renderRow(
      makePricedLine({ research_status: 'failed', research_note: 'Research timed out' }),
      makeMutations(), true,
    );
    await expand(user);
    expect(screen.queryByText(/research timed out/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /search again/i })).not.toBeInTheDocument();
  });

  it('drops the notice once the user has entered a price by hand', async () => {
    const user = userEvent.setup();
    renderRow(
      makeLine({
        research_status: 'failed', research_note: 'Research timed out',
        manual_unit_price: 15, manual_note: 'Custom part',
        selected_unit_price: 15, price_basis: 'unsourced', extended_price: 30, priced: true,
      }),
      makeMutations(), true,
    );
    await expand(user);
    expect(screen.queryByText(/research timed out/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /search again/i })).not.toBeInTheDocument();
  });

  it('does not offer the manual price form while the line is being researched', async () => {
    const user = userEvent.setup();
    renderRow(makeLine({ research_status: 'running' }), makeMutations(), true);
    await expand(user);
    // Agent sources landing would reset the form and lose a half-typed price.
    expect(screen.queryByLabelText(/^unit price/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /save price/i })).not.toBeInTheDocument();
    expect(screen.getByText('You can set a price once research finishes.')).toBeInTheDocument();
  });

  it('offers the manual price form again once research has finished', async () => {
    const user = userEvent.setup();
    const { setLine } = renderRow(makeLine({ research_status: 'running' }), makeMutations(), true);
    await expand(user);

    setLine(makeLine({ research_status: 'done', research_note: 'No independent pricing found' }));

    expect(await screen.findByLabelText(/^unit price/i)).toBeInTheDocument();
    expect(screen.queryByText('You can set a price once research finishes.')).not.toBeInTheDocument();
  });

  it('shows why research failed and offers to search again', async () => {
    const user = userEvent.setup();
    renderRow(
      makeLine({ research_status: 'failed', research_note: 'Research timed out' }),
      makeMutations(), true,
    );
    await expand(user);
    expect(screen.getByText(/research timed out/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Search again for Rack server' })).toBeEnabled();
  });

  it('offers no retry when research is unavailable', async () => {
    const user = userEvent.setup();
    renderRow(makeLine({ research_status: 'failed', research_note: 'Research timed out' }));
    await expand(user);
    expect(screen.getByText(/research timed out/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /search again/i })).not.toBeInTheDocument();
  });

  it('offers "Search again" on a line the agent priced, including one whose sources disagree', () => {
    renderRow(
      makePricedLine({
        research_status: 'done', sources_disagree: true,
        sources: [makeSource({ found_by: 'agent' }), makeSource({ id: 's2', found_by: 'agent', unit_price: 400 })],
      }),
      makeMutations(), true,
    );
    expect(screen.getByRole('button', { name: 'Search again for Rack server' })).toBeEnabled();
  });

  it('does not offer "Search again" on a line the person priced', () => {
    renderRow(makePricedLine({ research_status: 'done' }), makeMutations(), true);
    expect(screen.queryByRole('button', { name: /search again/i })).not.toBeInTheDocument();
  });

  it('does not offer "Search again" while the line is being researched or before research has run', () => {
    const { setLine } = renderRow(makeLine({ research_status: 'running' }), makeMutations(), true);
    expect(screen.queryByRole('button', { name: /search again/i })).not.toBeInTheDocument();
    setLine(makeLine());
    expect(screen.queryByRole('button', { name: /search again/i })).not.toBeInTheDocument();
  });

  it('says when a search found nothing new and the earlier sources were kept', async () => {
    const user = userEvent.setup();
    renderRow(
      makePricedLine({
        research_status: 'done', research_note: 'Searched again and found nothing new',
        sources: [makeSource({ found_by: 'agent' })],
      }),
      makeMutations(), true,
    );
    await expand(user);
    expect(screen.getByText('Searched again and found nothing new.')).toBeInTheDocument();
  });

  it('drops the nothing-new note once the person has priced the line themselves', async () => {
    const user = userEvent.setup();
    const kept = {
      research_status: 'done' as const, research_note: 'Searched again and found nothing new',
    };
    // A source of their own beside the agent's.
    const { setLine } = renderRow(
      makePricedLine({
        ...kept, sources: [makeSource({ found_by: 'agent' }), makeSource({ id: 's2', name: 'CDW' })],
      }),
      makeMutations(), true,
    );
    await expand(user);
    expect(screen.getByText('Found by agent')).toBeInTheDocument();
    expect(screen.queryByText('Searched again and found nothing new.')).not.toBeInTheDocument();

    // An override of the agent's price.
    setLine(makePricedLine({
      ...kept, sources: [makeSource({ found_by: 'agent' })],
      manual_unit_price: 90, manual_note: 'Volume discount', selected_unit_price: 90,
      price_basis: 'override', extended_price: 180,
    }));
    expect(screen.getByText('Found by agent')).toBeInTheDocument();
    expect(screen.queryByText('Searched again and found nothing new.')).not.toBeInTheDocument();
  });

  it('says nothing about research on a line the agent priced', async () => {
    const user = userEvent.setup();
    renderRow(
      makePricedLine({ research_status: 'done', sources: [makeSource({ found_by: 'agent' })] }),
      makeMutations(), true,
    );
    await expand(user);
    expect(screen.queryByText(/found no independent pricing/i)).not.toBeInTheDocument();
  });

  it('shows Google search suggestions in a sandboxed frame', async () => {
    const user = userEvent.setup();
    renderRow(makePricedLine({
      sources: [makeSource({ found_by: 'agent' })],
      research_search_suggestions: '<div>suggestions</div>',
    }));
    await expand(user);
    const frame = screen.getByTitle('Google Search suggestions');
    // Google's links open in a new tab, not inside the small frame.
    expect(frame).toHaveAttribute('srcdoc', '<base target="_blank"><div>suggestions</div>');
    // No scripts, no access to this page; links may open a normal tab.
    expect(frame).toHaveAttribute('sandbox', 'allow-popups allow-popups-to-escape-sandbox');
  });

  it('shows no search suggestions when none of the sources came from the agent', async () => {
    const user = userEvent.setup();
    renderRow(makePricedLine({
      sources: [makeSource(), makeSource({ id: 's2', name: 'CDW' })],
      research_search_suggestions: '<div>suggestions</div>',
    }));
    await expand(user);
    expect(screen.queryByTitle('Google Search suggestions')).not.toBeInTheDocument();
  });
});

describe('EstimateLineRow — research after an item edit', () => {
  const agentPriced = () => makePricedLine({
    research_status: 'done', sources: [makeSource({ found_by: 'agent' })],
  });

  // Mutations whose item save returns the estimate with this line in it.
  function savingReturns(line: EstimateLine) {
    const mutations = makeMutations();
    vi.mocked(mutations.updateLine.mutateAsync).mockResolvedValue(
      makeEstimate({ lines: [line], revision: 2 }),
    );
    return mutations;
  }

  async function saveItem(
    user: ReturnType<typeof userEvent.setup>, field: () => HTMLElement, value: string,
  ) {
    await expand(user);
    await user.clear(field());
    await user.type(field(), value);
    await user.click(screen.getByRole('button', { name: /save item/i }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Item saved'));
  }

  const partNumberInput = () => screen.getByLabelText(/^part number/i);

  it('researches the line again when its part number changes, and says the old prices went', async () => {
    vi.spyOn(toast, 'success').mockImplementation(() => '');
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    // The backend drops the agent's sources when the part number changes.
    const mutations = savingReturns(makeLine({ part_number: 'RS-950' }));
    renderRow(agentPriced(), mutations, true);

    await saveItem(userEvent.setup(), partNumberInput, 'RS-950');

    expect(mutations.research.mutate).toHaveBeenCalledWith({ line_ids: ['l1'] });
    expect(toast.info).toHaveBeenCalledWith(
      'Prices found for the old part number were removed. Researching again.',
    );
  });

  it('researches a renamed line that has no price yet, without a notice', async () => {
    vi.spyOn(toast, 'success').mockImplementation(() => '');
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    const mutations = savingReturns(makeLine({ description: 'Blade server' }));
    renderRow(makeLine(), mutations, true);

    await saveItem(userEvent.setup(), descriptionInput, 'Blade server');

    expect(mutations.research.mutate).toHaveBeenCalledWith({ line_ids: ['l1'] });
    expect(toast.info).not.toHaveBeenCalled();
  });

  it('does not start research after a quantity-only save', async () => {
    vi.spyOn(toast, 'success').mockImplementation(() => '');
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    const mutations = savingReturns(makeLine({ quantity: 5 }));
    renderRow(makeLine(), mutations, true);

    await saveItem(userEvent.setup(), quantityInput, '5');

    expect(mutations.research.mutate).not.toHaveBeenCalled();
    expect(toast.info).not.toHaveBeenCalled();
  });

  it('does not start research when the saved line still has a source', async () => {
    vi.spyOn(toast, 'success').mockImplementation(() => '');
    const mutations = savingReturns(makePricedLine({ description: 'Blade server' }));
    renderRow(makePricedLine(), mutations, true);

    await saveItem(userEvent.setup(), descriptionInput, 'Blade server');

    expect(mutations.research.mutate).not.toHaveBeenCalled();
  });

  it('does not start research when the saved line has a hand-entered price', async () => {
    vi.spyOn(toast, 'success').mockImplementation(() => '');
    const manual = {
      manual_unit_price: 15, manual_note: 'Custom part',
      selected_unit_price: 15, price_basis: 'unsourced' as const, extended_price: 30, priced: true,
    };
    const mutations = savingReturns(makeLine({ ...manual, description: 'Blade server' }));
    renderRow(makeLine(manual), mutations, true);

    await saveItem(userEvent.setup(), descriptionInput, 'Blade server');

    expect(mutations.research.mutate).not.toHaveBeenCalled();
  });

  const quotePricedLine = (overrides: Partial<EstimateLine> = {}) => makeLine({
    research_status: 'done', research_note: 'No independent pricing found',
    quote_item_index: 0, quote_unit_price: 7777.77,
    selected_unit_price: 7777.77, extended_price: 15555.54,
    price_basis: 'vendor_quote', priced: true, ...overrides,
  });
  // The same line once the backend has dropped the quote price with the old part number.
  const quotePriceDropped = (overrides: Partial<EstimateLine> = {}) => makeLine({
    part_number: 'RS-950', research_status: 'done', research_note: 'No independent pricing found',
    quote_item_index: 0, ...overrides,
  });

  it('starts no research when a renamed line is still priced from the quote', async () => {
    vi.spyOn(toast, 'success').mockImplementation(() => '');
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    // The backend keeps the quote price through a change of description.
    const mutations = savingReturns(quotePricedLine({ description: 'Blade server' }));
    renderRow(quotePricedLine(), mutations, true);

    await saveItem(userEvent.setup(), descriptionInput, 'Blade server');

    expect(mutations.research.mutate).not.toHaveBeenCalled();
    expect(toast.info).not.toHaveBeenCalled();
  });

  it('says the quote price went with the old part number, and researches the line again', async () => {
    vi.spyOn(toast, 'success').mockImplementation(() => '');
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    const mutations = savingReturns(quotePriceDropped());
    renderRow(quotePricedLine(), mutations, true);

    await saveItem(userEvent.setup(), partNumberInput, 'RS-950');

    expect(mutations.research.mutate).toHaveBeenCalledWith({ line_ids: ['l1'] });
    expect(toast.info).toHaveBeenCalledWith(
      'The quote price was removed with the old part number. Researching again.',
    );
    expect(toast.info).toHaveBeenCalledTimes(1);
  });

  it('says the line is being researched again when a run was already out', async () => {
    vi.spyOn(toast, 'success').mockImplementation(() => '');
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    // The run that was searching the old item picks the new one up itself.
    const mutations = savingReturns(quotePriceDropped({
      research_status: 'running', research_started_at: '2026-10-06T12:00:00Z',
    }));
    renderRow(quotePricedLine(), mutations, true);

    await saveItem(userEvent.setup(), partNumberInput, 'RS-950');

    expect(mutations.research.mutate).not.toHaveBeenCalled();
    expect(toast.info).toHaveBeenCalledWith(
      'The quote price was removed with the old part number. Researching again.',
    );
  });

  it('says the quote price went with the old part number where research is unavailable', async () => {
    vi.spyOn(toast, 'success').mockImplementation(() => '');
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    const mutations = savingReturns(quotePriceDropped());
    renderRow(quotePricedLine(), mutations);

    await saveItem(userEvent.setup(), partNumberInput, 'RS-950');

    expect(mutations.research.mutate).not.toHaveBeenCalled();
    expect(toast.info).toHaveBeenCalledWith('The quote price was removed with the old part number.');
  });

  it('does not start research where research is unavailable', async () => {
    vi.spyOn(toast, 'success').mockImplementation(() => '');
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    const mutations = savingReturns(makeLine({ part_number: 'RS-950' }));
    renderRow(agentPriced(), mutations);

    await saveItem(userEvent.setup(), partNumberInput, 'RS-950');

    expect(mutations.research.mutate).not.toHaveBeenCalled();
    expect(toast.info).toHaveBeenCalledWith('Prices found for the old part number were removed.');
  });
});

describe('EstimateLineRow — sources that disagree', () => {
  // Three prices for "the same" item, as the agent found them in a live run.
  const spread = [
    makeSource({ id: 's1', name: 'Vendor A', unit_price: 479.99, found_by: 'agent' }),
    makeSource({ id: 's2', name: 'Vendor B', unit_price: 202.99, found_by: 'agent' }),
    makeSource({ id: 's3', name: 'Vendor C', unit_price: 714.99, found_by: 'agent' }),
  ];
  const disagreeing = () => makePricedLine({
    sources: spread, suggested_unit_price: 479.99, selected_unit_price: 479.99,
    extended_price: 959.98, sources_disagree: true,
  });
  const notice = /these sources differ widely/i;

  it('flags the line while it is collapsed', () => {
    renderRow(disagreeing());
    expect(screen.getByText('Sources disagree')).toBeInTheDocument();
  });

  it('says how far apart the sources are and what to do about it', async () => {
    renderRow(disagreeing());
    await expand(userEvent.setup());

    expect(screen.getByText(notice)).toHaveTextContent(
      'These sources differ widely (lowest $202.99, highest $714.99). Check that each one is for '
      + 'this exact item, and remove any that are not.',
    );
    expect(screen.getByText(notice)).toHaveAttribute('role', 'status');
  });

  it('shows neither when the backend does not report a disagreement', async () => {
    // The same prices: whether they disagree is the backend's call, not the row's.
    renderRow(makePricedLine({ sources: spread, suggested_unit_price: 479.99 }));
    expect(screen.queryByText('Sources disagree')).not.toBeInTheDocument();

    await expand(userEvent.setup());
    expect(screen.queryByText(notice)).not.toBeInTheDocument();
  });
});

describe('EstimateLineRow — the vendor quote price', () => {
  const cameUpShort = (overrides: Partial<EstimateLine> = {}) => makeLine({
    research_status: 'done', research_note: 'No independent pricing found',
    quote_item_index: 0, quote_price_offer: 7777.77, ...overrides,
  });
  const quotePriced = (overrides: Partial<EstimateLine> = {}) => makeLine({
    research_status: 'done', research_note: 'No independent pricing found',
    quote_item_index: 0, quote_unit_price: 7777.77,
    selected_unit_price: 7777.77, extended_price: 15555.54,
    price_basis: 'vendor_quote', priced: true, ...overrides,
  });

  it('offers the quote price, with its amount, on a line research could not price', async () => {
    const user = userEvent.setup();
    const { mutations } = renderRow(cameUpShort(), makeMutations(), true);

    const button = screen.getByRole('button', { name: 'Use the quote price ($7,777.77) for Rack server' });
    expect(button).toHaveTextContent('Use the quote price ($7,777.77)');
    await user.click(button);

    expect(mutations.applyQuotePrices.mutate).toHaveBeenCalledWith(['l1'], expect.anything());
  });

  it('moves focus to the row\'s toggle once the quote price is applied', async () => {
    const user = userEvent.setup();
    renderRow(cameUpShort(), makeMutations(), true);
    // The button goes once the line is priced; focus must not go with it.
    await user.click(screen.getByRole('button', { name: /use the quote price/i }));
    expect(screen.getByRole('button', { name: /show details for rack server/i })).toHaveFocus();
  });

  it('leaves focus on the offer when the quote price could not be applied', async () => {
    const user = userEvent.setup();
    const mutations = makeMutations();
    // A refused request: the caller's onSuccess never runs.
    vi.mocked(mutations.applyQuotePrices.mutate).mockImplementation(() => {});
    renderRow(cameUpShort(), mutations, true);
    const button = screen.getByRole('button', { name: /use the quote price/i });
    await user.click(button);
    expect(mutations.applyQuotePrices.mutate).toHaveBeenCalled();
    expect(button).toHaveFocus();
  });

  it('does not offer the quote price when the backend offers none', () => {
    renderRow(cameUpShort({ quote_price_offer: null }), makeMutations(), true);
    expect(screen.queryByRole('button', { name: /use the quote price/i })).not.toBeInTheDocument();
  });

  it('disables the offer while it is being applied', () => {
    renderRow(cameUpShort(), makeMutations(['applyQuotePrices']), true);
    expect(screen.getByRole('button', { name: /use the quote price/i })).toBeDisabled();
  });

  it('disables the offer while a research request is being sent', () => {
    // "Search again" was just clicked; the line is about to stop having an offer.
    renderRow(cameUpShort(), makeMutations(['research']), true);
    expect(screen.getByRole('button', { name: /use the quote price/i })).toBeDisabled();
  });

  it('disables "Remove quote price" while it is being removed', async () => {
    const user = userEvent.setup();
    renderRow(quotePriced(), makeMutations(['removeQuotePrice']), true);
    await expand(user);
    expect(screen.getByRole('button', { name: 'Remove quote price for Rack server' })).toBeDisabled();
  });

  it('mentions the quote price in the notice when it is on offer', async () => {
    const user = userEvent.setup();
    renderRow(cameUpShort(), makeMutations(), true);
    await expand(user);
    expect(screen.getByText(/enter a price with a reason, or use the quote price/i)).toBeInTheDocument();
  });

  it('reports a later search that failed on the quote-priced notice', async () => {
    const user = userEvent.setup();
    // "Search again" on a quote-priced line timed out; the quote price stays.
    renderRow(quotePriced({ research_status: 'failed', research_note: 'Research timed out' }), makeMutations(), true);
    await expand(user);
    expect(screen.getByText(
      'Priced from the vendor quote because research found no independent price. '
      + 'The IGCE will say so. Research timed out. The quote price stands.',
    )).toBeInTheDocument();
  });

  it('says nothing more on the quote-priced notice when research simply found nothing', async () => {
    const user = userEvent.setup();
    renderRow(quotePriced(), makeMutations(), true);
    await expand(user);
    expect(screen.getByText(
      'Priced from the vendor quote because research found no independent price. The IGCE will say so.',
    )).toBeInTheDocument();
  });

  it('labels a line priced from the quote and can still search again', () => {
    renderRow(quotePriced(), makeMutations(), true);
    expect(screen.getByText('$7,777.77 each')).toBeInTheDocument();
    expect(screen.getByText('From vendor quote')).toHaveClass('bg-amber-100', 'text-amber-800');
    expect(screen.getByRole('button', { name: 'Search again for Rack server' })).toBeEnabled();
    expect(screen.queryByRole('button', { name: /use the quote price/i })).not.toBeInTheDocument();
  });

  it('offers "Search again" on a quote-priced line whatever research last recorded', () => {
    renderRow(quotePriced({ research_status: 'idle', research_note: null }), makeMutations(), true);
    expect(screen.getByRole('button', { name: 'Search again for Rack server' })).toBeEnabled();
  });

  it('explains a quote-priced line and removes the quote price', async () => {
    const user = userEvent.setup();
    const { mutations } = renderRow(quotePriced(), makeMutations(), true);
    await expand(user);

    const notice = screen.getByText(/priced from the vendor quote because research found no independent price/i);
    // The announcement is the sentence alone, not the button beside it.
    expect(notice).toHaveAttribute('role', 'status');
    expect(within(notice).queryByRole('button')).not.toBeInTheDocument();
    // The came-up-short notice and the empty-sources hint no longer apply.
    expect(screen.queryByText(/found no independent pricing for this item/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/no sources yet/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Remove quote price for Rack server' }));
    expect(mutations.removeQuotePrice.mutate).toHaveBeenCalledWith('l1', expect.anything());
    // The button goes with the quote price; focus stays on the row.
    expect(screen.getByRole('button', { name: /hide details for rack server/i })).toHaveFocus();
  });

  it('says the quote price was replaced when a price is entered by hand', async () => {
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    const user = userEvent.setup();
    const { mutations } = renderRow(quotePriced(), makeMutations(), true);
    await expand(user);

    await user.type(screen.getByLabelText(/^unit price/i), '7000');
    await user.type(screen.getByLabelText(/reason no independent pricing was found/i), 'Phone quote');
    await user.click(screen.getByRole('button', { name: /save price/i }));

    await waitFor(() => expect(mutations.updateLine.mutateAsync).toHaveBeenCalledWith({
      lineId: 'l1', data: { manual_unit_price: 7000, manual_note: 'Phone quote' },
    }));
    await waitFor(() => expect(toast.info).toHaveBeenCalledWith(
      'The quote price was replaced by the price you entered.',
    ));
  });

  it('says the quote price was replaced when a source is added', async () => {
    vi.spyOn(toast, 'info').mockImplementation(() => '');
    const user = userEvent.setup();
    renderRow(quotePriced(), makeMutations(), true);
    await expand(user);

    await user.click(screen.getByRole('button', { name: /^add source$/i }));
    await user.type(screen.getByLabelText(/source name/i), 'GSA Advantage');
    await user.type(screen.getByLabelText(/link or reference/i), 'https://www.gsaadvantage.gov/1');
    await user.type(screen.getByLabelText(/^unit price/i, { selector: '[id^="new-src-"]' }), '7000');
    await user.click(screen.getAllByRole('button', { name: /^add source$/i }).at(-1)!);

    await waitFor(() => expect(toast.info).toHaveBeenCalledWith(
      'The quote price was replaced by the new source.',
    ));
  });
});
